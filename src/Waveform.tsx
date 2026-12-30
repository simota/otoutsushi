import { memo, useMemo, useRef, useState } from "react";
import { playhead, usePlayhead } from "./playhead";
import { timeLabel } from "./types";

const WIDTH = 1200;
const STROKE = 1.7;

function Bars({ segments }: { segments: string[] }) {
  return (
    <path
      d={segments.join("")}
      stroke="#8caaa1"
      strokeWidth={STROKE}
      fill="none"
    />
  );
}
const StaticBars = memo(Bars);

function PlayedBars({
  segments,
  duration,
}: {
  segments: string[];
  duration: number;
}) {
  // Redrawn only when the playhead passes a bar, not on every frame.
  const played = usePlayhead((sec) =>
    Math.min(
      segments.length,
      Math.floor((sec / duration) * segments.length) + 1,
    ),
  );
  return (
    <path
      d={segments.slice(0, played).join("")}
      stroke="#44794c"
      strokeWidth={STROKE}
      fill="none"
    />
  );
}

function PlayheadLine({ duration }: { duration: number }) {
  const x = usePlayhead((sec) => (sec / duration) * WIDTH);
  return <line x1={x} x2={x} y1="0" y2="90" stroke="#1b3a32" strokeWidth="2" />;
}

export function Waveform({
  waveform,
  duration,
  start,
  end,
  onSeek,
  onSelect,
  snap,
}: {
  waveform: number[];
  duration: number;
  start: number;
  end: number;
  onSeek: (seconds: number) => void;
  /** A dragged span, for looping; a click without dragging seeks. */
  onSelect: (start: number, end: number) => void;
  /** Where a dragged span lands, e.g. on bar lines; shown while dragging. */
  snap?: (start: number, end: number) => [number, number] | null;
}) {
  // The span is kept with the drag: a release can arrive before `span` is rendered.
  const drag = useRef<{
    x: number;
    at: number;
    span: [number, number] | null;
  } | null>(null);
  const [span, setSpan] = useState<[number, number] | null>(null);
  const segments = useMemo(
    () =>
      waveform
        .filter((_, i) => i % 3 === 0)
        .map((v, i, all) => {
          const x = +((i / all.length) * WIDTH).toFixed(2);
          return `M${x} ${+(45 - v * 39).toFixed(2)}V${+(45 + v * 39).toFixed(2)}`;
        }),
    [waveform],
  );
  const value = usePlayhead((sec) => Math.round(sec * 10) / 10);
  return (
    <div
      className="waveform"
      role="slider"
      tabIndex={0}
      aria-label="再生位置"
      aria-valuemin={0}
      aria-valuemax={duration}
      aria-valuenow={value}
      aria-valuetext={`${timeLabel(value)} / ${timeLabel(duration)}`}
      onKeyDown={(e) => {
        // Seconds to move, or where to go, for each slider key.
        const steps: Record<string, number> = {
          ArrowRight: 1,
          ArrowUp: 1,
          ArrowLeft: -1,
          ArrowDown: -1,
          PageUp: 10,
          PageDown: -10,
        };
        const now = playhead.get();
        const to =
          e.key === "Home"
            ? 0
            : e.key === "End"
              ? duration
              : e.key in steps
                ? now + steps[e.key]
                : null;
        if (to === null) return;
        e.preventDefault();
        onSeek(Math.max(0, Math.min(duration, to)));
      }}
      onPointerDown={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        const at = Math.max(
          0,
          Math.min(duration, ((e.clientX - r.left) / r.width) * duration),
        );
        drag.current = { x: e.clientX, at, span: null };
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => {
        const from = drag.current;
        if (!from) return;
        // A few pixels of movement still count as a click, also on the way back.
        if (Math.abs(e.clientX - from.x) < 5) {
          from.span = null;
          setSpan(null);
          return;
        }
        const r = e.currentTarget.getBoundingClientRect();
        const at = Math.max(
          0,
          Math.min(duration, ((e.clientX - r.left) / r.width) * duration),
        );
        from.span = [Math.min(from.at, at), Math.max(from.at, at)];
        setSpan(snap?.(...from.span) ?? from.span);
      }}
      onPointerUp={() => {
        const from = drag.current;
        drag.current = null;
        setSpan(null);
        if (!from) return;
        const { span } = from;
        if (span && span[1] - span[0] >= 0.2) onSelect(span[0], span[1]);
        else onSeek(from.at);
      }}
      onPointerCancel={() => {
        drag.current = null;
        setSpan(null);
      }}
    >
      <svg viewBox="0 0 1200 90" preserveAspectRatio="none" aria-hidden="true">
        <rect
          x={((span?.[0] ?? start) / duration) * WIDTH}
          width={
            (((span?.[1] ?? end) - (span?.[0] ?? start)) / duration) * WIDTH
          }
          height="90"
          fill={span ? "#d3e4c6" : "#e6efdf"}
        />
        <StaticBars segments={segments} />
        <PlayedBars segments={segments} duration={duration} />
        <PlayheadLine duration={duration} />
      </svg>
    </div>
  );
}
