import { partGain, type MixerState } from "./mixer";
import { loopable } from "./player";
import {
  pendingEvents,
  synthSchedule,
  type SynthSchedule,
  type Voices,
} from "./synth";
import { looped } from "./trainer";
import { seconds, ticks, type Project } from "./types";

/**
 * The transport of one playback run: where it starts, the count-in, what repeats, the
 * metronome and the transcription's sound, frame by frame. It owns no audio nodes and
 * no React state: it reads a clock, drives a deck (the recording's player) and asks
 * voices for sounds, so its timing can be tested with a fake clock.
 */

export type LoopMode = "off" | "range" | "song" | "playlist";
export interface Span {
  start: number;
  end: number;
}

/**
 * The span played over and over: the selected range, or the whole song. A range too
 * short to repeat plays on, so the player, the transcription sound and the speed
 * trainer's pass count all read the same answer.
 */
export function activeLoop(
  mode: LoopMode,
  start: number,
  end: number,
  duration: number,
): Span | null {
  if (mode === "range") return loopable(start, end) ? { start, end } : null;
  if (mode === "song") return { start: 0, end: duration };
  return null;
}

/** Where ⏮ and Home go: the start of the repeated span, else the song's start. */
export const homePosition = (loop: Span | null) => loop?.start ?? 0;

/**
 * Where pressing play starts from `position`: at the song's end, or outside a repeated
 * range, it starts over (from the span's start); otherwise null, to play on from there.
 */
export function resumePosition(
  position: number,
  duration: number,
  loop: Span | null,
) {
  if (position >= duration) return homePosition(loop);
  if (loop && (position < loop.start || position >= loop.end))
    return loop.start;
  return null;
}

/** Beats per minute at `tick`, from a tempo map sorted by tick. */
export function bpmAt(p: Project, tick: number) {
  let bpm = p.tempo_map[0].bpm;
  for (const point of p.tempo_map) if (point.tick <= tick) bpm = point.bpm;
  return bpm;
}

/**
 * One bar of clicks at the tempo where playback starts: a click per beat of the time
 * signature (eighths in 6/8), slower at a slower speed.
 */
export function countIn(p: Project, from: number, rate: number) {
  const bpm = bpmAt(p, ticks(p, from));
  const interval = ((4 / p.beat_type) * 60) / bpm / rate;
  return { clicks: p.beats, interval };
}

/**
 * The next metronome click at or after `now`: its beat (counted from tick 0, the start
 * of a full bar even with a pickup), when it sounds, and whether it starts a bar.
 */
export function nextBeat(p: Project, now: number) {
  const unit = 1920 / p.beat_type;
  const beat = Math.ceil(ticks(p, now) / unit);
  return { beat, at: seconds(p, beat * unit), accent: beat % p.beats === 0 };
}

/** How far ahead of the playhead sounds are scheduled, in seconds of the song. */
export const LOOKAHEAD = 0.12;
// Time from start() to the first sound, so it is scheduled before it is due.
const START_DELAY = 0.02;

/** The recording's player as the transport drives it (see Player). */
export interface Deck {
  position(): number;
  seek(sec: number): void;
  play(at: number): void;
  pause(): void;
}

/** What a run reads every frame. Changing these must not restart the audio. */
export interface Settings {
  p: Project | null | undefined;
  rate: number;
  semitones: number;
  loop: Span | null;
  metronome: boolean;
  mixer: MixerState;
}

export interface RunOptions {
  /** The audio clock, in seconds (AudioContext.currentTime). */
  clock: () => number;
  deck: Deck;
  voices: Voices;
  settings: () => Settings;
  /** Play the transcription's notes instead of the recording. */
  synth: boolean;
  /** Click one bar before playing. */
  countIn: boolean;
  from: number;
  onPosition: (sec: number) => void;
  /** A pass of the loop ended and the next began (for the speed trainer). */
  onLap: () => void;
  /** The transcription sound reached the song's end; the recording reports its own. */
  onEnd: () => void;
}

export interface Run {
  /** Advances to the clock's time. Returns false once the run has nothing more to do. */
  frame(): boolean;
  /** Moves the playhead. During the count-in, where playback will start instead. */
  seek(sec: number): void;
  /** Stops the sound; the run is not used again. */
  stop(): void;
}

export function startRun(options: RunOptions): Run {
  const { clock, deck, voices, settings, synth } = options;
  let begin = options.from;
  let startAt = clock() + START_DELAY;
  const { p: song, rate: startRate } = settings();
  if (options.countIn && song) {
    const { clicks, interval } = countIn(song, begin, startRate);
    for (let i = 0; i < clicks; i++)
      voices.click(i === 0, startAt + i * interval);
    startAt += clicks * interval;
  }
  let appliedRate = startRate;
  // The song position heard at a clock time; the transcription sound counts from it.
  let anchor = { clock: startAt, sec: begin };
  // Notes and clicks already handed to the voices.
  const scheduled = new Set<string>();
  let schedule: { p: Project; value: SynthSchedule } | null = null;
  let last = begin;
  let stopped = false;

  const restartFrom = (sec: number) => {
    voices.silence();
    anchor = { clock: clock(), sec };
    scheduled.clear();
  };

  if (!synth) {
    deck.seek(begin);
    deck.play(startAt);
  }

  return {
    frame() {
      if (stopped) return false;
      const { p, rate, loop, metronome, mixer, semitones } = settings();
      if (!p) return false;
      const time = clock();
      const counting = time < startAt;
      let now = counting
        ? begin
        : synth
          ? anchor.sec + (time - anchor.clock) * appliedRate
          : deck.position();
      if (now < last - 0.05) {
        // Playback went back, by the loop or a seek: its beats sound again.
        for (const key of scheduled)
          if (key.startsWith("beat-")) scheduled.delete(key);
        if (loop && looped(last, now, loop)) options.onLap();
      }
      last = now;
      if (rate !== appliedRate && !counting) {
        // Follow a speed change from where we are, without restarting the audio.
        appliedRate = rate;
        restartFrom(now);
      }
      if (synth) {
        if (loop && now >= loop.end) {
          now = loop.start;
          restartFrom(now);
        }
        if (now >= p.duration_sec) {
          options.onEnd();
          return false;
        }
      }
      options.onPosition(Math.min(now, p.duration_sec));
      const ahead = LOOKAHEAD * appliedRate;
      // When something at song time `sec` sounds on the audio clock.
      const due = (sec: number) =>
        time + Math.max(0, (sec - now) / appliedRate);
      if (synth && !counting) {
        if (schedule?.p !== p) schedule = { p, value: synthSchedule(p) };
        for (const n of pendingEvents(schedule.value, now, now + ahead)) {
          if (scheduled.has(n.id)) continue;
          scheduled.add(n.id);
          voices.part(n.track, partGain(mixer, n.track));
          if (n.drums) voices.drum(n, due(n.onset));
          else
            voices.note(
              { ...n, pitch: n.pitch + semitones },
              due(n.onset),
              (n.offset - Math.max(now, n.onset)) / appliedRate,
              // A note joined late keeps its pitch: its effect timing is from the start.
              n.onset >= now ? n.effect : undefined,
            );
        }
        for (const t of p.tracks) voices.part(t.id, partGain(mixer, t.id));
      }
      if (metronome && !counting) {
        const { beat, at, accent } = nextBeat(p, now);
        const key = `beat-${beat}`;
        if (at - now < ahead && !scheduled.has(key)) {
          scheduled.add(key);
          voices.click(accent, due(at));
        }
      }
      return true;
    },
    seek(sec) {
      if (stopped) return;
      if (clock() < startAt) {
        begin = sec;
        anchor = { clock: startAt, sec };
      } else restartFrom(sec);
    },
    stop() {
      if (stopped) return;
      stopped = true;
      deck.pause();
      if (!synth) options.onPosition(deck.position());
      voices.dispose();
    },
  };
}
