/**
 * Speed trainer: a loop that starts slow and speeds up by a step every few repeats,
 * until the target speed. Practising a hard passage this way is the usual route from
 * playing it correctly to playing it in time.
 */
export interface Trainer {
  /** Speed of the first pass. */
  start: number;
  /** Added after every `every` passes. */
  step: number;
  every: number;
  /** Speed kept once reached. */
  target: number;
}

export const MIN_RATE = 0.5;
export const MAX_RATE = 1.5;
export const DEFAULT_TRAINER: Trainer = {
  start: 0.7,
  step: 0.05,
  every: 2,
  target: 1,
};

const round = (v: number) => Number(v.toFixed(2));
const clamp = (v: number) => Math.min(MAX_RATE, Math.max(MIN_RATE, v));

/** A trainer within the player's speeds, speeding up towards a target not below its start. */
export function validTrainer(t: Partial<Trainer> | null | undefined): Trainer {
  const number = (v: unknown, fallback: number) =>
    typeof v === "number" && Number.isFinite(v) ? v : fallback;
  const start = round(clamp(number(t?.start, DEFAULT_TRAINER.start)));
  const target = Math.max(
    start,
    round(clamp(number(t?.target, DEFAULT_TRAINER.target))),
  );
  const step = round(
    Math.min(0.5, Math.max(0.01, number(t?.step, DEFAULT_TRAINER.step))),
  );
  const every = Math.min(
    16,
    Math.max(1, Math.round(number(t?.every, DEFAULT_TRAINER.every))),
  );
  return { start, step, every, target };
}

/** Speed after `laps` completed passes. */
export function trainerRate(t: Trainer, laps: number) {
  return round(
    Math.min(t.target, t.start + t.step * Math.floor(laps / t.every)),
  );
}

/** Passes left at the current speed before the next step; null once at the target. */
export function lapsToNextStep(t: Trainer, laps: number) {
  if (trainerRate(t, laps) >= t.target) return null;
  return t.every - (laps % t.every);
}

/**
 * Whether playback went from `before` to `now` by repeating the loop, rather than by a
 * seek: it was near the loop's end and is near its start.
 */
export function looped(
  before: number,
  now: number,
  loop: { start: number; end: number },
) {
  const length = loop.end - loop.start;
  const near = Math.min(0.5, length / 4);
  return (
    now < before - 0.05 &&
    before >= loop.end - near &&
    Math.abs(now - loop.start) <= near
  );
}
