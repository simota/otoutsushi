import { seconds, ticks, type Project } from "./types";

// Within this much past a boundary, stepping back skips to the one before it, so a
// repeated press keeps moving while playback carries the position forward.
const GRACE_SEC = 0.5;

function step(targets: number[], now: number, direction: -1 | 1) {
  return direction < 0
    ? ([...targets].reverse().find((t) => t < now - GRACE_SEC) ?? 0)
    : targets.find((t) => t > now + 0.01);
}

/** The start of the bar before or after `now`, or undefined past the last bar. */
export function barTarget(p: Project, now: number, direction: -1 | 1) {
  const bar = (p.beats * 1920) / p.beat_type;
  const last = Math.ceil(ticks(p, p.duration_sec) / bar);
  const starts = [0];
  for (let i = 0; i <= last; i++) {
    const sec = seconds(p, i * bar);
    if (sec > 0 && sec < p.duration_sec) starts.push(sec);
  }
  return step(starts, now, direction);
}

/** The start of the section before or after `now`, or undefined past the last one. */
export function sectionTarget(p: Project, now: number, direction: -1 | 1) {
  return step(
    [0, ...(p.sections ?? []).map((s) => s.start_sec).filter((t) => t > 0)],
    now,
    direction,
  );
}
