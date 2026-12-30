import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import {
  measureRange,
  measuresSpan,
  shiftSpan,
  spanMeasures,
  type Span,
} from "./barRangeModel";
import { timeLabel, type Project } from "./types";

const measureLabel = (n: number) => (n === 0 ? "弱起" : String(n));

/**
 * The selected span in bars, under the waveform: choose bars by number, step to the
 * next or previous bars of the same length, and snap drags to bar lines. The span is
 * the one the loop, the range mix export, chord copying and the note filter use.
 */
export function BarRange({
  project,
  span,
  snap,
  onSnap,
  onSelect,
}: {
  project: Project;
  span: Span | null;
  snap: boolean;
  onSnap: (snap: boolean) => void;
  onSelect: (span: Span) => void;
}) {
  const range = measureRange(project);
  const measures = span && spanMeasures(project, span);
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [error, setError] = useState("");
  // The fields show the selected bars, also after a drag or a section loop.
  useEffect(() => {
    setFirst(measures ? String(measures.first) : "");
    setLast(measures ? String(measures.last) : "");
    setError("");
  }, [measures?.first, measures?.last]);
  if (!range) return null;
  const previous = span && shiftSpan(project, span, -1);
  const next = span && shiftSpan(project, span, 1);
  const choose = () => {
    const a = Number(first);
    const b = last.trim() ? Number(last) : a;
    const chosen = first.trim() ? measuresSpan(project, a, b) : null;
    if (!chosen) {
      setError(
        `${measureLabel(range.first)}〜${range.last}小節の範囲で、開始が終了以前になるよう指定してください`,
      );
      return;
    }
    setError("");
    onSelect(chosen);
  };
  return (
    <div className="bar-range" role="group" aria-label="小節で範囲を選ぶ">
      <span className="bar-range-current" aria-live="polite">
        {!span || !measures
          ? "範囲：なし"
          : measures.aligned
            ? `範囲：${measureLabel(measures.first)}${
                measures.last === measures.first ? "" : `〜${measures.last}`
              }小節（${timeLabel(span.start)}〜${timeLabel(span.end)}）`
            : `範囲：${timeLabel(span.start)}〜${timeLabel(span.end)}（${measureLabel(measures.first)}〜${measures.last}小節の途中）`}
      </span>
      <button
        type="button"
        className="bar-range-step"
        aria-label="前の同じ長さの小節へ"
        aria-keyshortcuts="PageUp"
        title={
          measures?.aligned
            ? "同じ小節数だけ前へ移します（PageUp）"
            : "小節線に合った範囲を選ぶと移せます"
        }
        disabled={!previous}
        onClick={() => previous && onSelect(previous)}
      >
        <ChevronLeft size={14} />
      </button>
      <button
        type="button"
        className="bar-range-step"
        aria-label="次の同じ長さの小節へ"
        aria-keyshortcuts="PageDown"
        title={
          measures?.aligned
            ? "同じ小節数だけ後ろへ移します（PageDown。4小節ずつの練習など）"
            : "小節線に合った範囲を選ぶと移せます"
        }
        disabled={!next}
        onClick={() => next && onSelect(next)}
      >
        <ChevronRight size={14} />
      </button>
      <form
        className="bar-range-fields"
        // The app says which bars the song has; the browser's own bubble would not.
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          choose();
        }}
      >
        <input
          type="number"
          inputMode="numeric"
          aria-label="開始小節"
          min={range.first}
          max={range.last}
          step={1}
          value={first}
          onChange={(e) => setFirst(e.target.value)}
        />
        <span aria-hidden="true">〜</span>
        <input
          type="number"
          inputMode="numeric"
          aria-label="終了小節"
          min={range.first}
          max={range.last}
          step={1}
          value={last}
          onChange={(e) => setLast(e.target.value)}
        />
        <span>小節</span>
        <button type="submit" className="button">
          選択
        </button>
      </form>
      <label className="check bar-range-snap">
        <input
          type="checkbox"
          checked={snap}
          onChange={(e) => onSnap(e.target.checked)}
        />
        ドラッグを小節線に合わせる
      </label>
      {error && (
        <p className="bar-range-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
