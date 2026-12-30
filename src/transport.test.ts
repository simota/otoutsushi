import { describe, expect, it } from "vitest";
import type { Voices } from "./synth";
import {
  activeLoop,
  countIn,
  homePosition,
  nextBeat,
  resumePosition,
  startRun,
  type Deck,
  type Settings,
} from "./transport";
import type { Project } from "./types";

// 120 BPM in 4/4: a beat (480 ticks) is half a second, a bar two seconds.
const note = (id: string, beat: number, beats: number, pitch = 60) => ({
  id,
  pitch,
  velocity: 90,
  start_tick: beat * 480,
  duration_tick: beats * 480,
});
function song(values: Partial<Project> = {}): Project {
  return {
    duration_sec: 10,
    first_beat_sec: 0,
    beats: 4,
    beat_type: 4,
    tempo_map: [{ tick: 0, bpm: 120 }],
    tracks: [
      {
        id: "guitar",
        instrument: "guitar",
        notes: [note("a", 0, 1), note("b", 1, 1), note("c", 6, 1)],
      },
      { id: "drums", instrument: "drums", notes: [note("kick", 2, 0.25, 36)] },
    ],
    ...values,
  } as unknown as Project;
}

/** A fake audio clock, deck and voices: what the run asks for, at which clock time. */
function rig(
  values: Partial<Settings> = {},
  options: Partial<Parameters<typeof startRun>[0]> = {},
) {
  let time = 100;
  const sounds: string[] = [];
  const calls: string[] = [];
  const settings: Settings = {
    p: song(),
    rate: 1,
    semitones: 0,
    loop: null,
    metronome: false,
    mixer: { volumes: {}, muted: [], solo: null },
    ...values,
  };
  let deckPosition = options.from ?? 0;
  const deck: Deck = {
    position: () => deckPosition,
    seek: (sec) => calls.push(`seek ${sec}`),
    play: (at) => calls.push(`play ${at.toFixed(2)}`),
    pause: () => calls.push("pause"),
  };
  const gains = new Map<string, number>();
  const voices: Voices = {
    click: (accent, at) =>
      sounds.push(`click${accent ? "!" : ""} ${at.toFixed(2)}`),
    part: (track, gain) => gains.set(track, gain),
    note: (e, at, duration) =>
      sounds.push(
        `${e.track} ${e.pitch} ${at.toFixed(2)}+${duration.toFixed(2)}`,
      ),
    drum: (e, at) => sounds.push(`drum ${e.pitch} ${at.toFixed(2)}`),
    silence: () => sounds.push("silence"),
    dispose: () => calls.push("dispose"),
  };
  const positions: number[] = [];
  let laps = 0;
  let ended = 0;
  const run = startRun({
    clock: () => time,
    deck,
    voices,
    settings: () => settings,
    synth: false,
    countIn: false,
    from: 0,
    onPosition: (sec) => positions.push(Number(sec.toFixed(3))),
    onLap: () => laps++,
    onEnd: () => ended++,
    ...options,
  });
  return {
    run,
    settings,
    sounds,
    calls,
    gains,
    positions,
    laps: () => laps,
    ended: () => ended,
    /** Moves the clock to `t` seconds after the run started, and runs a frame. */
    at(t: number, position?: number) {
      time = 100 + t;
      if (position !== undefined) deckPosition = position;
      return run.frame();
    },
  };
}

describe("the repeated span", () => {
  it("is the selected range, or the whole song", () => {
    expect(activeLoop("range", 2, 4, 10)).toEqual({ start: 2, end: 4 });
    expect(activeLoop("song", 2, 4, 10)).toEqual({ start: 0, end: 10 });
    expect(activeLoop("off", 2, 4, 10)).toBeNull();
    // A playlist repeats songs, not a span of one.
    expect(activeLoop("playlist", 2, 4, 10)).toBeNull();
  });

  it("is none for a range too short to repeat, so playback goes on", () => {
    expect(activeLoop("range", 2, 2.1, 10)).toBeNull();
    // Rounded spans a float error short of 0.2 s still repeat.
    expect(activeLoop("range", 0.01, 0.21, 10)).not.toBeNull();
  });

  it("decides where play and Home start", () => {
    const range = { start: 2, end: 4 };
    expect(homePosition(range)).toBe(2);
    expect(homePosition(null)).toBe(0);
    expect(resumePosition(10, 10, null)).toBe(0);
    expect(resumePosition(10, 10, range)).toBe(2);
    expect(resumePosition(5, 10, range)).toBe(2);
    expect(resumePosition(1, 10, range)).toBe(2);
    expect(resumePosition(3, 10, range)).toBeNull();
    expect(resumePosition(3, 10, null)).toBeNull();
  });
});

describe("count-in and metronome beats", () => {
  it("clicks one bar at the tempo where playback starts, slower at a slower speed", () => {
    const p = song({
      tempo_map: [
        { tick: 0, bpm: 120 },
        { tick: 1920, bpm: 60 },
      ],
    });
    expect(countIn(p, 0, 1)).toEqual({ clicks: 4, interval: 0.5 });
    expect(countIn(p, 3, 1)).toEqual({ clicks: 4, interval: 1 });
    expect(countIn(p, 0, 0.5)).toEqual({ clicks: 4, interval: 1 });
  });

  it("counts eighths in 6/8", () => {
    expect(countIn(song({ beats: 6, beat_type: 8 }), 0, 1)).toEqual({
      clicks: 6,
      interval: 0.25,
    });
  });

  it("finds the next beat and accents the bar's first", () => {
    expect(nextBeat(song(), 0)).toEqual({ beat: 0, at: 0, accent: true });
    expect(nextBeat(song(), 0.4)).toEqual({ beat: 1, at: 0.5, accent: false });
    expect(nextBeat(song(), 1.9)).toEqual({ beat: 4, at: 2, accent: true });
  });
});

describe("a playback run", () => {
  it("plays the recording from where it starts, shortly after starting", () => {
    const r = rig({}, { from: 3 });
    expect(r.calls).toEqual(["seek 3", "play 100.02"]);
    r.at(0.5, 3.48);
    expect(r.positions).toEqual([3.48]);
    // The recording's own sound: the transport adds nothing.
    expect(r.sounds).toEqual([]);
  });

  it("counts in a bar before the recording, holding the playhead meanwhile", () => {
    const r = rig({ rate: 0.5 }, { from: 0, countIn: true });
    // Four clicks a second apart at half speed, the first accented.
    expect(r.sounds).toEqual([
      "click! 100.02",
      "click 101.02",
      "click 102.02",
      "click 103.02",
    ]);
    expect(r.calls).toEqual(["seek 0", "play 104.02"]);
    r.at(2, 0);
    expect(r.positions).toEqual([0]);
  });

  it("moves where a counting-in run starts when the playhead is moved", () => {
    const r = rig({}, { from: 0, countIn: true, synth: true });
    r.at(1);
    r.run.seek(5);
    r.at(1.5);
    expect(r.positions).toEqual([0, 5]);
    // Once counted in, the transcription plays from there.
    r.at(2.52);
    expect(r.positions.at(-1)).toBe(5.5);
  });

  it("schedules each of the transcription's notes once, ahead of time, at its part's gain", () => {
    const r = rig(
      {
        semitones: 2,
        mixer: { volumes: { guitar: 0.5 }, muted: ["drums"], solo: null },
      },
      { synth: true },
    );
    r.at(0.02);
    expect(r.sounds).toEqual(["guitar 62 100.02+0.50"]);
    r.at(0.03);
    expect(r.sounds).toHaveLength(1);
    r.at(0.42);
    expect(r.sounds).toEqual([
      "guitar 62 100.02+0.50",
      "guitar 62 100.52+0.50",
    ]);
    r.at(0.92);
    expect(r.sounds.at(-1)).toBe("drum 36 101.02");
    expect(r.gains).toEqual(
      new Map([
        ["guitar", 0.5],
        ["drums", 0],
      ]),
    );
    // The deck is left alone.
    expect(r.calls).toEqual([]);
  });

  it("follows a speed change from where it is, without repeating sounded notes", () => {
    const r = rig({}, { synth: true });
    r.at(0.02);
    r.at(1.02);
    expect(r.positions.at(-1)).toBe(1);
    r.settings.rate = 0.5;
    r.at(1.52);
    expect(r.sounds.at(-1)).toBe("silence");
    r.at(2.52);
    // Half a second of song per second of clock from the change at 1.5 s.
    expect(r.positions.at(-1)).toBe(2);
  });

  it("repeats the loop with the transcription sound and counts each pass", () => {
    const r = rig({ loop: { start: 2, end: 4 } }, { synth: true, from: 2 });
    r.at(0.02);
    r.at(1.02);
    r.at(2.02);
    // At the end of the span it starts over from its start.
    expect(r.positions.at(-1)).toBe(2);
    expect(r.sounds.at(-1)).toBe("silence");
    r.at(2.12);
    expect(r.laps()).toBe(1);
    expect(r.positions.at(-1)).toBeCloseTo(2.1);
  });

  it("counts a pass when the recording's player loops", () => {
    const r = rig({ loop: { start: 2, end: 4 } }, { from: 2 });
    r.at(1, 3.9);
    r.at(1.2, 2.1);
    expect(r.laps()).toBe(1);
    // A seek back from the middle of the span is not a pass.
    r.at(1.5, 3);
    r.at(1.6, 2.2);
    expect(r.laps()).toBe(1);
  });

  it("plays on past a range too short to repeat", () => {
    const r = rig(
      { loop: activeLoop("range", 2, 2.1, 10) },
      { synth: true, from: 2 },
    );
    r.at(0.02);
    r.at(0.52);
    expect(r.positions.at(-1)).toBe(2.5);
  });

  it("ends the transcription sound at the song's end", () => {
    const r = rig({}, { synth: true, from: 9 });
    expect(r.at(0.5)).toBe(true);
    expect(r.at(1.1)).toBe(false);
    expect(r.ended()).toBe(1);
  });

  it("clicks the metronome once per beat, and again after going back", () => {
    const r = rig({ metronome: true }, { from: 0 });
    r.at(0.1, 0.4);
    r.at(0.15, 0.45);
    expect(r.sounds).toEqual(["click 100.20"]);
    r.at(1.5, 1.9);
    expect(r.sounds.at(-1)).toBe("click! 101.60");
    r.at(1.6, 0.45);
    expect(r.sounds.at(-1)).toBe("click 101.65");
  });

  it("stops the deck, reports where it stopped and releases its sounds", () => {
    const r = rig({}, { from: 1 });
    r.at(0.5, 1.5);
    r.calls.length = 0;
    r.run.stop();
    expect(r.calls).toEqual(["pause", "dispose"]);
    expect(r.positions.at(-1)).toBe(1.5);
    expect(r.at(0.6)).toBe(false);
  });
});
