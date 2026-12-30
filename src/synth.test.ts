import { describe, expect, it } from "vitest";
import { pendingEvents, synthSchedule } from "./synth";
import type { Project } from "./types";

// 120 BPM: one beat (480 ticks) is half a second.
const note = (id: string, beat: number, beats: number) => ({
  id,
  pitch: 60,
  velocity: 90,
  start_tick: beat * 480,
  duration_tick: beats * 480,
});
const project = {
  first_beat_sec: 0,
  tempo_map: [{ tick: 0, bpm: 120 }],
  tracks: [
    {
      id: "guitar",
      instrument: "guitar",
      notes: [note("late", 8, 1), note("held", 0, 8), note("early", 1, 1)],
    },
    { id: "drums", instrument: "drums", notes: [note("kick", 2, 0.25)] },
  ],
} as unknown as Project;

describe("synth schedule", () => {
  const schedule = synthSchedule(project);

  it("orders every part's notes by onset and keeps their part", () => {
    expect(schedule.events.map((e) => e.id)).toEqual([
      "held",
      "early",
      "kick",
      "late",
    ]);
    expect(schedule.events.find((e) => e.id === "kick")).toMatchObject({
      track: "drums",
      drums: true,
      onset: 1,
    });
    expect(schedule.longest).toBe(4);
  });

  it("finds notes starting soon and notes already sounding, but not finished or distant ones", () => {
    const ids = (from: number, until: number) =>
      pendingEvents(schedule, from, until).map((e) => e.id);
    expect(ids(0, 0.12)).toEqual(["held"]);
    expect(ids(0.45, 0.57)).toEqual(["held", "early"]);
    // A long note that began well before the window is still found.
    expect(ids(3.5, 3.6)).toEqual(["held"]);
    expect(ids(4, 4.12)).toEqual(["late"]);
    expect(ids(4.6, 4.7)).toEqual([]);
  });
});
