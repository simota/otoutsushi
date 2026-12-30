import { expect, it } from "vitest";
import {
  DEFAULT_TRAINER,
  lapsToNextStep,
  looped,
  trainerRate,
  validTrainer,
} from "./trainer";

it("speeds up by the step after every few passes, up to the target", () => {
  const t = { start: 0.7, step: 0.05, every: 2, target: 0.8 };

  expect([0, 1, 2, 3, 4, 5, 6, 40].map((n) => trainerRate(t, n))).toEqual([
    0.7, 0.7, 0.75, 0.75, 0.8, 0.8, 0.8, 0.8,
  ]);
});

it("counts the passes left before the next step", () => {
  const t = { start: 0.7, step: 0.1, every: 3, target: 0.9 };

  expect([0, 1, 2, 3, 5, 6].map((n) => lapsToNextStep(t, n))).toEqual([
    3,
    2,
    1,
    3,
    1,
    null,
  ]);
});

it("keeps settings within the player's speeds", () => {
  expect(validTrainer(null)).toEqual(DEFAULT_TRAINER);
  expect(validTrainer({ start: 0.1, step: 0, every: 0.2, target: 9 })).toEqual({
    start: 0.5,
    step: 0.01,
    every: 1,
    target: 1.5,
  });
  // The target is never below the start: the trainer only speeds up.
  expect(validTrainer({ start: 1.2, target: 0.8 })).toMatchObject({
    start: 1.2,
    target: 1.2,
  });
  expect(
    validTrainer({ start: Number.NaN, every: 99, step: 0.333 }),
  ).toMatchObject({ start: 0.7, every: 16, step: 0.33 });
});

it("tells a pass of the loop from a seek", () => {
  const loop = { start: 10, end: 14 };

  expect(looped(13.98, 10.02, loop)).toBe(true);
  // A seek back from the middle of the loop is not a pass.
  expect(looped(12, 10, loop)).toBe(false);
  // Neither is moving forward, or a jump to elsewhere.
  expect(looped(10.02, 10.05, loop)).toBe(false);
  expect(looped(13.9, 5, loop)).toBe(false);
  // A short loop scales the margin to its length.
  expect(looped(1.18, 1.01, { start: 1, end: 1.2 })).toBe(true);
});
