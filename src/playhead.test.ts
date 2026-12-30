import { afterEach, describe, expect, it, vi } from "vitest";
import { playhead } from "./playhead";

describe("playhead", () => {
  afterEach(() => playhead.set(0));

  it("notifies subscribers only when the position changes", () => {
    const listener = vi.fn();
    const stop = playhead.subscribe(listener);
    playhead.set(1.5);
    playhead.set(1.5);
    expect(listener).toHaveBeenCalledTimes(1);
    expect(playhead.get()).toBe(1.5);
    stop();
    playhead.set(2);
    expect(listener).toHaveBeenCalledTimes(1);
  });
});
