import { expect, it } from "vitest";
import {
  UNDO_LIMIT,
  freshHistory,
  recordEdit,
  redoEdit,
  markSaved,
  undoEdit,
  hasUnsaved,
  type EditHistory,
} from "./editHistory";

/** Edits from "s0" to "s1", "s2"…, returning the history and the current state. */
function edits(count: number, history: EditHistory<string> = freshHistory()) {
  let current = "s0";
  for (let i = 1; i <= count; i++) {
    history = recordEdit(history, current);
    current = `s${i}`;
  }
  return { history, current };
}

it("is unsaved after an edit, and saved again once undone back to the file", () => {
  let { history } = edits(1);
  expect(hasUnsaved(history)).toBe(true);
  history = undoEdit(history, "s1");
  expect(history.past).toEqual([]);
  expect(history.future).toEqual(["s1"]);
  expect(hasUnsaved(history)).toBe(false);
  history = redoEdit(history, "s0");
  expect(history.past).toEqual(["s0"]);
  expect(hasUnsaved(history)).toBe(true);
});

it("counts from the last save in either direction", () => {
  let { history } = edits(2);
  history = markSaved(history);
  expect(hasUnsaved(history)).toBe(false);
  history = undoEdit(history, "s2");
  expect(hasUnsaved(history)).toBe(true);
  history = undoEdit(history, "s1");
  history = redoEdit(history, "s0");
  expect(hasUnsaved(history)).toBe(true);
  history = redoEdit(history, "s1");
  expect(hasUnsaved(history)).toBe(false);
  expect(history.past).toEqual(["s0", "s1"]);
});

it("loses the saved version for good once an edit replaces the redo stack holding it", () => {
  let { history } = edits(1);
  history = markSaved(history);
  history = undoEdit(history, "s1");
  history = recordEdit(history, "s0");
  expect(history.future).toEqual([]);
  expect(history.fromSaved).toBeNull();
  history = undoEdit(history, "s1b");
  expect(hasUnsaved(history)).toBe(true);
  history = markSaved(history);
  expect(hasUnsaved(history)).toBe(false);
});

it("keeps the last UNDO_LIMIT states and forgets a saved version older than them", () => {
  let { history } = edits(UNDO_LIMIT);
  expect(history.past).toHaveLength(UNDO_LIMIT);
  expect(history.fromSaved).toBe(UNDO_LIMIT);
  ({ history } = edits(UNDO_LIMIT + 1));
  expect(history.past).toHaveLength(UNDO_LIMIT);
  expect(history.past[0]).toBe("s1");
  expect(history.fromSaved).toBeNull();
  for (let i = 0; i < UNDO_LIMIT; i++) history = undoEdit(history, "x");
  expect(hasUnsaved(history)).toBe(true);
});
