/** Undo and redo for a song's edits, and where its saved version lies among them. */
export interface EditHistory<T> {
  /** Earlier states, the most recent last. */
  past: T[];
  /** States undone, the next to redo last. */
  future: T[];
  /**
   * Undo steps from the current state to the saved one: 0 when they are the same,
   * negative when it lies in the redo stack, null once no undo or redo reaches it.
   */
  fromSaved: number | null;
}

/** Undo steps kept; older states are dropped. */
export const UNDO_LIMIT = 40;

/** A song as opened or just saved by a job: nothing to undo, nothing unsaved. */
export function freshHistory<T>(): EditHistory<T> {
  return { past: [], future: [], fromSaved: 0 };
}

/** Whether the current state differs from the saved one. */
export function hasUnsaved(history: EditHistory<unknown>) {
  return history.fromSaved !== 0;
}

/** Records an edit made from `previous`; it clears the redo stack. */
export function recordEdit<T>(
  { past, fromSaved }: EditHistory<T>,
  previous: T,
): EditHistory<T> {
  const steps = fromSaved === null || fromSaved < 0 ? null : fromSaved + 1;
  return {
    past: [...past.slice(1 - UNDO_LIMIT), previous],
    future: [],
    // Dropped with the oldest state, or with the redo stack holding it.
    fromSaved: steps !== null && steps <= UNDO_LIMIT ? steps : null,
  };
}

/** Moves back to the last past state, keeping `current` to redo. */
export function undoEdit<T>(
  { past, future, fromSaved }: EditHistory<T>,
  current: T,
): EditHistory<T> {
  return {
    past: past.slice(0, -1),
    future: [...future, current],
    fromSaved: fromSaved === null ? null : fromSaved - 1,
  };
}

/** Moves forward to the last undone state, keeping `current` to undo. */
export function redoEdit<T>(
  { past, future, fromSaved }: EditHistory<T>,
  current: T,
): EditHistory<T> {
  return {
    past: [...past, current],
    future: future.slice(0, -1),
    fromSaved: fromSaved === null ? null : fromSaved + 1,
  };
}

/** The current state has been saved; undo and redo stay available. */
export function markSaved<T>(history: EditHistory<T>): EditHistory<T> {
  return { ...history, fromSaved: 0 };
}
