import type { Project } from "./types";
import { fretted, seconds } from "./types";
import { linkTargets } from "./techniques";

/** How the transcription sound plays a note's techniques (see playNote). */
export interface SynthEffect {
  /** Semitones the pitch rises early in the note. */
  bend?: number;
  vibrato?: boolean;
  /** Palm muted (short) or dead (a short click without a clear pitch). */
  mute?: "palm" | "dead";
  /** Semitones the pitch glides to by the note's end: a slide into the next note. */
  glide?: number;
}

export interface SynthEvent {
  id: string;
  track: string;
  drums: boolean;
  pitch: number;
  velocity: number;
  onset: number;
  offset: number;
  effect?: SynthEffect;
}

export interface SynthSchedule {
  /** Sorted by onset. */
  events: SynthEvent[];
  /** Longest note, which bounds how far back a still-sounding note can start. */
  longest: number;
}

export function synthSchedule(p: Project): SynthSchedule {
  const events: SynthEvent[] = p.tracks.flatMap((t) => {
    const targets = fretted(t.instrument) ? linkTargets(t.notes) : null;
    return t.notes.map((n) => {
      const event: SynthEvent = {
        id: n.id,
        track: t.id,
        drums: t.instrument === "drums",
        pitch: n.pitch,
        velocity: n.velocity,
        onset: seconds(p, n.start_tick),
        offset: seconds(p, n.start_tick + n.duration_tick),
      };
      if (!targets) return event;
      const effect: SynthEffect = {};
      if (n.bend) effect.bend = n.bend;
      if (n.vibrato) effect.vibrato = true;
      if (n.dead) effect.mute = "dead";
      else if (n.palm_mute) effect.mute = "palm";
      const target = n.link === "slide" ? targets.get(n.id) : undefined;
      if (target) effect.glide = target.pitch - n.pitch;
      if (Object.keys(effect).length) event.effect = effect;
      return event;
    });
  });
  events.sort((a, b) => a.onset - b.onset);
  return {
    events,
    longest: events.reduce((m, e) => Math.max(m, e.offset - e.onset), 0),
  };
}

/** Notes still sounding at `from` or starting before `until`, without scanning every note. */
export function pendingEvents(
  { events, longest }: SynthSchedule,
  from: number,
  until: number,
) {
  let low = 0;
  let high = events.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (events[mid].onset < from - longest) low = mid + 1;
    else high = mid;
  }
  const found: SynthEvent[] = [];
  for (let i = low; i < events.length && events[i].onset < until; i++)
    if (events[i].offset > from) found.push(events[i]);
  return found;
}

const noise = new WeakMap<BaseAudioContext, Map<number, AudioBuffer>>();

function noiseBuffer(ctx: BaseAudioContext, length: number) {
  let buffers = noise.get(ctx);
  if (!buffers) noise.set(ctx, (buffers = new Map()));
  let buffer = buffers.get(length);
  if (!buffer) {
    buffer = ctx.createBuffer(
      1,
      Math.round(ctx.sampleRate * length),
      ctx.sampleRate,
    );
    const samples = buffer.getChannelData(0);
    for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1;
    buffers.set(length, buffer);
  }
  return buffer;
}

function release(
  sounding: Set<AudioScheduledSourceNode>,
  node: AudioScheduledSourceNode,
  ...nodes: AudioNode[]
) {
  sounding.add(node);
  node.onended = () => {
    sounding.delete(node);
    node.disconnect();
    for (const other of nodes) other.disconnect();
  };
}

// Short synthetic kit: a falling sine for the kick, filtered noise for snare and hat.
export function playDrum(
  ctx: AudioContext,
  out: AudioNode,
  sounding: Set<AudioScheduledSourceNode>,
  pitch: number,
  at: number,
  velocity: number,
) {
  const length = pitch === 36 ? 0.25 : pitch === 38 ? 0.18 : 0.06;
  const gain = ctx.createGain();
  gain.gain.setValueAtTime((velocity / 127) * 0.5, at);
  gain.gain.exponentialRampToValueAtTime(0.001, at + length);
  let node: AudioScheduledSourceNode;
  const nodes: AudioNode[] = [gain];
  if (pitch === 36) {
    const osc = ctx.createOscillator();
    osc.frequency.setValueAtTime(120, at);
    osc.frequency.exponentialRampToValueAtTime(45, at + length);
    osc.connect(gain);
    node = osc;
  } else {
    const source = ctx.createBufferSource();
    source.buffer = noiseBuffer(ctx, length);
    const filter = ctx.createBiquadFilter();
    filter.type = pitch === 38 ? "bandpass" : "highpass";
    filter.frequency.value = pitch === 38 ? 1800 : 7000;
    source.connect(filter).connect(gain);
    node = source;
    nodes.push(filter);
  }
  release(sounding, node, ...nodes);
  gain.connect(out);
  node.start(at);
  node.stop(at + length + 0.01);
}

export function playNote(
  ctx: AudioContext,
  out: AudioNode,
  sounding: Set<AudioScheduledSourceNode>,
  pitch: number,
  at: number,
  duration: number,
  velocity: number,
  effect: SynthEffect = {},
) {
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  const nodes: AudioNode[] = [gain];
  osc.type = "triangle";
  const frequency = 440 * 2 ** ((pitch - 69) / 12);
  // A muted string stops early; a dead note is only a short, quiet click.
  const length =
    effect.mute === "dead"
      ? 0.04
      : effect.mute === "palm"
        ? Math.min(Math.max(0.04, duration), 0.15)
        : Math.max(0.04, duration);
  osc.frequency.setValueAtTime(frequency, at);
  if (effect.bend)
    osc.frequency.exponentialRampToValueAtTime(
      frequency * 2 ** (effect.bend / 12),
      at + Math.min(0.25, length * 0.4),
    );
  if (effect.glide) {
    osc.frequency.setValueAtTime(frequency, at + length * 0.6);
    osc.frequency.exponentialRampToValueAtTime(
      frequency * 2 ** (effect.glide / 12),
      at + length,
    );
  }
  let lfo: OscillatorNode | null = null;
  if (effect.vibrato) {
    lfo = ctx.createOscillator();
    const depth = ctx.createGain();
    lfo.frequency.value = 5.5;
    depth.gain.value = frequency * 0.012;
    lfo.connect(depth).connect(osc.frequency);
    nodes.push(depth, lfo);
    lfo.start(at);
    lfo.stop(at + length + 0.01);
  }
  release(sounding, osc, ...nodes);
  const level = (velocity / 127) * (effect.mute === "dead" ? 0.07 : 0.14);
  gain.gain.setValueAtTime(0, at);
  gain.gain.linearRampToValueAtTime(level, at + 0.008);
  gain.gain.exponentialRampToValueAtTime(0.001, at + length);
  osc.connect(gain).connect(out);
  osc.start(at);
  osc.stop(at + length + 0.01);
}

/**
 * The sounds a playback run makes: clicks for the count-in and metronome, and the
 * transcription's notes, each part through its own gain so muting or soloing silences
 * it at once, even mid-note. Kept apart from the run's timing (transport.ts), which
 * decides what sounds when and is tested against a recording of these calls.
 */
export interface Voices {
  /** A metronome or count-in click; `accent` on the first beat of a bar. */
  click(accent: boolean, at: number): void;
  /** Sets a part's gain, creating its output the first time. */
  part(track: string, gain: number): void;
  /** A note of a part whose gain was set with part(). */
  note(
    event: Pick<SynthEvent, "track" | "pitch" | "velocity">,
    at: number,
    duration: number,
    effect?: SynthEffect,
  ): void;
  drum(
    event: Pick<SynthEvent, "track" | "pitch" | "velocity">,
    at: number,
  ): void;
  /** Stops everything scheduled or sounding. */
  silence(): void;
  /** Silences and disconnects the parts' outputs; the voices are not used again. */
  dispose(): void;
}

export function webAudioVoices(ctx: AudioContext, master: AudioNode): Voices {
  const sounding = new Set<AudioScheduledSourceNode>();
  const parts = new Map<string, { node: GainNode; gain: number }>();
  const output = (track: string) => parts.get(track)?.node ?? master;
  const voices: Voices = {
    click(accent, at) {
      playNote(ctx, master, sounding, accent ? 96 : 89, at, 0.025, 65);
    },
    part(track, gain) {
      const part = parts.get(track);
      if (!part) {
        const node = ctx.createGain();
        node.gain.value = gain;
        node.connect(master);
        parts.set(track, { node, gain });
      } else if (part.gain !== gain) {
        part.node.gain.setTargetAtTime(gain, ctx.currentTime, 0.01);
        part.gain = gain;
      }
    },
    note(event, at, duration, effect) {
      playNote(
        ctx,
        output(event.track),
        sounding,
        event.pitch,
        at,
        duration,
        event.velocity,
        effect,
      );
    },
    drum(event, at) {
      playDrum(
        ctx,
        output(event.track),
        sounding,
        event.pitch,
        at,
        event.velocity,
      );
    },
    silence() {
      for (const node of sounding) node.stop();
      sounding.clear();
    },
    dispose() {
      voices.silence();
      for (const { node } of parts.values()) node.disconnect();
      parts.clear();
    },
  };
  return voices;
}
