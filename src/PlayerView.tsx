import { memo, useEffect, useRef, useState } from "react";
import { Plus, Repeat2, Trash2 } from "lucide-react";
import { ChordDiagram, chordDiagramHeight } from "./ChordDiagram";
import { composing } from "./ime";
import { playhead, usePlayhead } from "./playhead";
import {
  seconds,
  timeLabel,
  type Chord,
  type LyricLine,
  type Project,
  type Section,
} from "./types";
import type { ReactNode } from "react";
import type { Voicing } from "./voicings";

/** Pixels per second of the scrolling chord lane. */
const PX = 90;

export interface ChordSpan {
  chord: Chord;
  start: number;
  end: number;
  name: string;
}

/** Chords with the time each sounds until, from the score positions. */
export function chordSpans(
  project: Project,
  name: (c: Chord) => string,
): ChordSpan[] {
  const starts = project.chords.map((c) => seconds(project, c.tick));
  return project.chords.map((chord, i) => ({
    chord,
    start: starts[i],
    end: starts[i + 1] ?? project.duration_sec,
    name: name(chord),
  }));
}

/** Index of the last item starting at or before `t`, or -1. */
export function currentIndex(starts: number[], t: number) {
  let low = 0;
  let high = starts.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (starts[mid] <= t) low = mid + 1;
    else high = mid;
  }
  return low - 1;
}

function barTimes(project: Project) {
  const bar = (project.beats * 1920) / project.beat_type;
  const times = [];
  for (let tick = 0; ; tick += bar) {
    const t = seconds(project, tick);
    if (t >= project.duration_sec || times.length > 5000) break;
    if (t >= 0) times.push(t);
  }
  return times;
}

const Lane = memo(function Lane({
  spans,
  bars,
  onSeek,
}: {
  spans: ChordSpan[];
  bars: number[];
  onSeek: (t: number) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  // Moves with the playhead outside React, so the lane scrolls every frame without re-rendering.
  // With reduced motion the lane steps once per bar instead of gliding.
  useEffect(() => {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const move = () => {
      let t = playhead.get();
      // The last bar line at or before the playhead (bars ascend).
      if (still) t = bars[currentIndex(bars, t)] ?? 0;
      if (ref.current) ref.current.style.transform = `translateX(${-t * PX}px)`;
    };
    move();
    return playhead.subscribe(move);
  }, [bars]);
  return (
    <div className="chord-lane" aria-hidden="true">
      <div className="lane-track" ref={ref}>
        {bars.map((t) => (
          <span key={t} className="lane-bar" style={{ left: t * PX }} />
        ))}
        {spans.map((s) => (
          <button
            key={s.chord.id}
            tabIndex={-1}
            className="lane-chord"
            style={{ left: s.start * PX, width: (s.end - s.start) * PX - 3 }}
            onClick={() => onSeek(s.start)}
          >
            {s.name}
          </button>
        ))}
      </div>
      <span className="lane-now" />
    </div>
  );
});

function NowPlaying({
  spans,
  diagram,
}: {
  spans: ChordSpan[];
  diagram?: (c: Chord) => Voicing;
}) {
  const starts = spans.map((s) => s.start);
  const index = usePlayhead((t) => currentIndex(starts, t));
  const now = spans[index];
  const next = spans[index + 1];
  return (
    // Not a live region: chords change every few seconds while playing, and announcing
    // each would talk over everything else. The chord sheet lists them.
    <div className="now-playing">
      <div className="now-chord">
        <small>現在のコード</small>
        <strong className={now ? undefined : "none"}>{now?.name ?? "—"}</strong>
        {diagram && (
          <DiagramSlot size={2.2}>
            {now && <ChordDiagram voicing={diagram(now.chord)} size={2.2} />}
          </DiagramSlot>
        )}
      </div>
      <div className="next-chord">
        <small>次</small>
        <strong className={next ? undefined : "none"}>
          {next?.name ?? "—"}
        </strong>
        {diagram && (
          <DiagramSlot size={1.4}>
            {next && <ChordDiagram voicing={diagram(next.chord)} size={1.4} />}
          </DiagramSlot>
        )}
      </div>
    </div>
  );
}

// Holds the tallest diagram's height, so the page does not shift as chords change.
function DiagramSlot({
  size,
  children,
}: {
  size: number;
  children: ReactNode;
}) {
  return <div style={{ height: chordDiagramHeight(size) }}>{children}</div>;
}

function Lyrics({
  lines,
  busy,
  onEdit,
  onDelete,
  onSeek,
}: {
  lines: LyricLine[];
  busy: boolean;
  onEdit: (id: string, text: string) => void;
  onDelete: (id: string) => void;
  onSeek: (t: number) => void;
}) {
  const starts = lines.map((l) => l.start_sec);
  const index = usePlayhead((t) => currentIndex(starts, t));
  // Words of the current line already sung; changes a few times per second at most.
  // Counted without building an array: the selector runs on every frame.
  const sung = usePlayhead((t) => {
    if (index < 0) return 0;
    let count = 0;
    for (const w of lines[index].words) if (w.start_sec <= t) count++;
    return count;
  });
  const [editing, setEditing] = useState<string | null>(null);
  const [text, setText] = useState("");
  // The line being edited stays while playback moves on, so its draft is not lost.
  const edited = lines.findIndex((l) => l.id === editing);
  const near = [index - 1, index, index + 1, index + 2];
  const shown = [...new Set([...near, edited])]
    .filter((i) => i >= 0 && i < lines.length)
    .sort((a, b) => a - b);
  return (
    <ol className="lyrics-lines">
      {shown.map((i) => {
        const line = lines[i];
        return (
          <li key={line.id} className={i === index ? "current" : ""}>
            {editing === line.id ? (
              <input
                aria-label="歌詞を編集"
                disabled={busy}
                autoFocus
                maxLength={500}
                value={text}
                onChange={(e) => setText(e.target.value)}
                onBlur={() => setEditing(null)}
                onKeyDown={(e) => {
                  if (composing(e)) return;
                  if (e.key === "Enter" && text.trim()) {
                    onEdit(line.id, text.trim());
                    setEditing(null);
                  }
                  if (e.key === "Escape") setEditing(null);
                }}
              />
            ) : (
              <>
                <button
                  className="lyric-text"
                  title="この行へ移動"
                  onClick={() => onSeek(line.start_sec)}
                  onDoubleClick={() => {
                    if (busy) return;
                    setText(line.text);
                    setEditing(line.id);
                  }}
                >
                  {i === index && line.words.length
                    ? line.words.map((w, k) => (
                        <span key={k} className={k < sung ? "sung" : ""}>
                          {w.text}
                        </span>
                      ))
                    : line.text}
                </button>
                <span className="lyric-actions">
                  <button
                    disabled={busy}
                    onClick={() => {
                      setText(line.text);
                      setEditing(line.id);
                    }}
                  >
                    編集
                  </button>
                  <button
                    aria-label={`「${line.text}」を削除`}
                    title="この行を削除"
                    disabled={busy}
                    onClick={() => onDelete(line.id)}
                  >
                    <Trash2 size={13} />
                  </button>
                </span>
              </>
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function SectionList({
  project,
  busy,
  onChange,
  onLoop,
  onSeek,
}: {
  project: Project;
  busy: boolean;
  onChange: (sections: Section[]) => void;
  onLoop: (start: number, end: number) => void;
  onSeek: (t: number) => void;
}) {
  const sections = project.sections ?? [];
  const edit = (next: Section[]) =>
    onChange(next.map((s) => ({ ...s, edited: true })));
  // The first split of a song without sections also starts one at the beginning: the
  // strip draws sections from 0, and the first one cannot be deleted.
  const starts = sections.length ? sections.map((s) => s.start_sec) : [0];
  // A section needs some length: no split near another one or the end.
  const blocked = usePlayhead(
    (t) =>
      t > project.duration_sec - 0.5 ||
      starts.some((start) => Math.abs(start - t) < 0.5),
  );
  return (
    <div className="section-list">
      <div className="player-heading">
        <h2>曲の構成</h2>
        <button
          className="text-button"
          disabled={busy || blocked}
          title={
            blocked
              ? "区切りや曲の終わりから0.5秒以上離れた位置で区切れます"
              : undefined
          }
          onClick={() => {
            const at = Math.round(playhead.get() * 1000) / 1000;
            const section = (start_sec: number) => ({
              id: crypto.randomUUID().replaceAll("-", ""),
              start_sec,
              label: "セクション",
              edited: true,
            });
            edit(
              [
                ...(sections.length ? sections : [section(0)]),
                section(at),
              ].sort((a, b) => a.start_sec - b.start_sec),
            );
          }}
        >
          <Plus size={14} />
          再生位置で区切る
        </button>
      </div>
      {!sections.length && (
        <p className="hint">
          解析すると曲の構成を推定します。再生位置で区切って追加することもできます。
        </p>
      )}
      <ol>
        {sections.map((s, i) => {
          const end = sections[i + 1]?.start_sec ?? project.duration_sec;
          return (
            <li key={s.id}>
              <button
                className="section-time"
                onClick={() => onSeek(s.start_sec)}
              >
                {timeLabel(s.start_sec)}
              </button>
              <input
                key={`${s.id}:${s.label}`}
                aria-label={`${timeLabel(s.start_sec)}のセクション名`}
                disabled={busy}
                defaultValue={s.label}
                maxLength={40}
                onBlur={(e) => {
                  const label = e.target.value.trim();
                  if (label && label !== s.label)
                    edit(
                      sections.map((x) =>
                        x.id === s.id ? { ...x, label } : x,
                      ),
                    );
                  else e.target.value = s.label;
                }}
                onKeyDown={(e) => {
                  if (!composing(e) && e.key === "Enter")
                    e.currentTarget.blur();
                }}
              />
              <button
                aria-label={`${s.label}をループ`}
                title="このセクションをループ"
                onClick={() => onLoop(s.start_sec, end)}
              >
                <Repeat2 size={14} />
              </button>
              <button
                aria-label={`${s.label}の区切りを削除`}
                title="前のセクションとつなげる"
                disabled={busy || i === 0}
                onClick={() => edit(sections.filter((x) => x.id !== s.id))}
              >
                <Trash2 size={13} />
              </button>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

export function PlayerView({
  project,
  busy,
  chordLabel,
  diagram,
  onSeek,
  lyricsPanel,
  onLyricEdit,
  onLyricDelete,
  sectionPanel,
}: {
  project: Project;
  busy: boolean;
  chordLabel: (c: Chord) => string;
  diagram?: (c: Chord) => Voicing;
  onSeek: (t: number) => void;
  lyricsPanel: ReactNode;
  onLyricEdit: (id: string, text: string) => void;
  onLyricDelete: (id: string) => void;
  sectionPanel: ReactNode;
}) {
  const spans = chordSpans(project, chordLabel);
  const bars = barTimes(project);
  const lines = project.lyrics ?? [];
  return (
    <div className="player-view">
      {spans.length ? (
        <>
          <NowPlaying spans={spans} diagram={diagram} />
          <Lane spans={spans} bars={bars} onSeek={onSeek} />
        </>
      ) : (
        <p className="hint">コードはまだ推定されていません。</p>
      )}
      <section className="lyrics-panel" aria-label="歌詞">
        {lyricsPanel}
        {lines.length ? (
          <Lyrics
            lines={lines}
            busy={busy}
            onEdit={onLyricEdit}
            onDelete={onLyricDelete}
            onSeek={onSeek}
          />
        ) : null}
      </section>
      {sectionPanel}
    </div>
  );
}

const SECTION_COLORS: Record<string, string> = {
  イントロ: "#dfe8d4",
  アウトロ: "#dfe8d4",
  サビ: "#f4d9a8",
};
const VERSE_COLORS = ["#cfe3e8", "#e3d6ee", "#f0dcd4", "#d9e6c8", "#e8e0c8"];

/** The song's form across its whole length, under the waveform. */
export function SectionStrip({
  project,
  onSeek,
}: {
  project: Project;
  onSeek: (t: number) => void;
}) {
  const sections = project.sections ?? [];
  const names = [...new Set(sections.map((s) => s.label))];
  // The selector runs on every frame; the starts are listed once per render.
  const starts = sections.map((s) => s.start_sec);
  const current = usePlayhead((t) => currentIndex(starts, t));
  if (!sections.length) return null;
  return (
    <ol className="section-strip" aria-label="曲の構成">
      {sections.map((s, i) => {
        const end = sections[i + 1]?.start_sec ?? project.duration_sec;
        return (
          <li
            key={s.id}
            style={{
              width: `${((end - s.start_sec) / project.duration_sec) * 100}%`,
            }}
          >
            <button
              className={i === current ? "current" : ""}
              aria-current={i === current ? "true" : undefined}
              title={`${s.label}（${timeLabel(s.start_sec)}）`}
              style={{
                background:
                  SECTION_COLORS[s.label] ??
                  VERSE_COLORS[names.indexOf(s.label) % VERSE_COLORS.length],
              }}
              onClick={() => onSeek(s.start_sec)}
            >
              {s.label}
            </button>
          </li>
        );
      })}
    </ol>
  );
}
