import { describe, expect, it } from "vitest";
import { nextBend, noteKeyAction, steppedNote } from "./noteKeys";

describe("note keys", () => {
  it("map keys to edits of the selected note", () => {
    expect(noteKeyAction(".", false)).toEqual({ kind: "step", direction: 1 });
    expect(noteKeyAction(",", false)).toEqual({ kind: "step", direction: -1 });
    expect(noteKeyAction("ArrowUp", false)).toEqual({
      kind: "pitch",
      semitones: 1,
    });
    expect(noteKeyAction("ArrowDown", true)).toEqual({
      kind: "pitch",
      semitones: -12,
    });
    expect(noteKeyAction("Backspace", false)).toEqual({ kind: "delete" });
    expect(noteKeyAction("C", true)).toEqual({ kind: "confirm" });
    expect(noteKeyAction("h", false)).toEqual({
      kind: "technique",
      technique: "legato",
    });
    expect(noteKeyAction("M", false)).toEqual({
      kind: "technique",
      technique: "palm_mute",
    });
    expect(noteKeyAction("b", false)).toEqual({ kind: "bend" });
    // Return presses a focused button; other keys keep their meaning.
    expect(noteKeyAction("Enter", false)).toBeNull();
    expect(noteKeyAction("l", false)).toBeNull();
    expect(noteKeyAction("ArrowLeft", false)).toBeNull();
  });

  it("cycle the bend and step through the listed notes", () => {
    expect([undefined, 1, 2, 3, 4].map(nextBend)).toEqual([1, 2, 3, 4, 0]);
    const ids = ["a", "b", "c"];
    expect(steppedNote(ids, "b", 1)).toBe("c");
    expect(steppedNote(ids, "c", 1)).toBe("c");
    expect(steppedNote(ids, "a", -1)).toBe("a");
    // A selection the list does not show starts from its first or last note.
    expect(steppedNote(ids, "z", 1)).toBe("a");
    expect(steppedNote(ids, "z", -1)).toBe("c");
    expect(steppedNote([], "a", 1)).toBeNull();
  });
});
