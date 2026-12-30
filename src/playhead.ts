import { useSyncExternalStore } from "react";

// The playback position changes every frame. Keeping it out of React state lets only the
// components that show it re-render, and only when what they show actually changes.
let current = 0;
const listeners = new Set<() => void>();

export const playhead = {
  get: () => current,
  set(seconds: number) {
    if (seconds === current) return;
    current = seconds;
    for (const listener of listeners) listener();
  },
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

/** Re-renders only when `select` returns a different value, e.g. whole seconds. */
export function usePlayhead<T>(select: (seconds: number) => T): T {
  return useSyncExternalStore(playhead.subscribe, () => select(current));
}
