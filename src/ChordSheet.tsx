import { memo, useMemo } from "react";
import { ChordDiagram } from "./ChordDiagram";
import type { Chord, Project } from "./types";
import {
  beatNumber,
  chordName,
  degreeName,
  scorePosition,
  scoreStart,
  ticks,
} from "./types";
import type { Voicing } from "./voicings";

const BARS_PER_ROW = 4;

/**
 * Index of the first of the ascending `values` above `value` (`inclusive`: not below it).
 */
function bound(values: number[], value: number, inclusive: boolean) {
  let low = 0;
  let high = values.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (values[mid] < value || (!inclusive && values[mid] === value))
      low = mid + 1;
    else high = mid;
  }
  return low;
}

/**
 * Section names and sung words by bar: a section is named in the bar it starts in, and a
 * lyric line's words in the bars they are sung in (the whole line in its first bar when
 * it has no word times, e.g. after an edit).
 */
export function barAnnotations(p: Project) {
  const bar = ((480 * 4) / p.beat_type) * p.beats;
  // A section or word placed on the bar line may sit a hair before it in seconds.
  const barOf = (sec: number) => Math.floor((ticks(p, sec) + 10) / bar);
  const sections = new Map<number, string>();
  for (const s of p.sections ?? []) sections.set(barOf(s.start_sec), s.label);
  const sung = new Map<number, string[]>();
  const add = (b: number, text: string, newLine: boolean) => {
    const parts = sung.get(b) ?? [];
    if (newLine || !parts.length) parts.push(text);
    else parts[parts.length - 1] += text;
    sung.set(b, parts);
  };
  const lines = [...(p.lyrics ?? [])]
    .filter((l) => l.text.trim())
    .sort((a, b) => a.start_sec - b.start_sec);
  for (const line of lines) {
    // Word times apply only while the words still spell the line.
    const words =
      line.words.length &&
      line.words
        .map((w) => w.text)
        .join("")
        .replace(/\s/g, "") === line.text.replace(/\s/g, "")
        ? line.words
        : [{ start_sec: line.start_sec, text: line.text }];
    let previous: number | null = null;
    for (const w of words) {
      const b = barOf(w.start_sec);
      add(b, previous === b ? w.text : w.text.trimStart(), previous === null);
      previous = b;
    }
  }
  const lyrics = new Map(
    [...sung].map(([b, parts]) => [b, parts.map((t) => t.trim()).join(" / ")]),
  );
  return { sections, lyrics };
}

/** What the sheet shows of a song, apart from the bar being played and the selection. */
function sheetModel(p: Project, offset: number, degree: boolean) {
  const beat = (480 * 4) / p.beat_type;
  const bar = beat * p.beats;
  const first = scoreStart(p);
  const nameOf = (c: Chord) =>
    degree ? degreeName(c, p.key_fifths) : chordName(c, p.key_fifths, offset);
  const chords = [...p.chords].sort((a, b) => a.tick - b.tick);
  // The sorted chords' ticks: a bar's chords and the one sounding at a tick are found by
  // binary search.
  const chordTicks = chords.map((c) => c.tick);
  const showPositions = chords.some((c) => c.tick % beat !== 0);
  let last = ticks(p, p.duration_sec);
  for (const tick of chordTicks) last = Math.max(last, tick + beat);
  const bars = Math.max(1, Math.ceil(last / bar));
  const at = new Map(chords.map((c) => [c.tick, c]));
  // A chord is not carried into bars that were never analysed.
  let analysed = ticks(p, Number(p.analysis.range_end_sec ?? p.duration_sec));
  for (const t of p.tracks)
    for (const n of t.notes)
      analysed = Math.max(analysed, n.start_tick + n.duration_tick);
  // The last chord starting at or before the tick.
  const sounding = (tick: number): Chord | undefined =>
    chords[bound(chordTicks, tick, false) - 1];
  const rows = Array.from(
    { length: Math.ceil(bars / BARS_PER_ROW) },
    (_, r) => r,
  );
  const { sections, lyrics } = barAnnotations(p);
  const used = new Map<string, Chord>();
  for (const c of chords) {
    const name = nameOf(c);
    if (!used.has(name)) used.set(name, c);
  }
  return {
    p,
    beat,
    bar,
    first,
    nameOf,
    chordTicks,
    showPositions,
    bars,
    at,
    analysed,
    sounding,
    rows,
    sections,
    lyrics,
    used,
  };
}
type SheetModel = ReturnType<typeof sheetModel>;

export function ChordSheet({
  project: p,
  selectedTick = null,
  currentTick = null,
  onSelect,
  offset = 0,
  degree = false,
  diagram,
  onCycle,
}: {
  /** Voicing to draw for a chord; omitted when diagrams do not apply. */
  diagram?: (c: Chord) => Voicing;
  onCycle?: (c: Chord) => void;
  project: Project;
  /** Semitones to name chords as played shapes rather than sounding pitch. */
  offset?: number;
  /** Name chords as scale degrees of the key signature (I, IV, VIm…). */
  degree?: boolean;
  selectedTick?: number | null;
  currentTick?: number | null;
  onSelect?: (tick: number) => void;
}) {
  // The sheet re-renders for every bar played: everything but the playing bar is kept,
  // and only the rows whose highlight or selection changes render again.
  const model = useMemo(
    () => sheetModel(p, offset, degree),
    [p, offset, degree],
  );
  const { bar, bars, used } = model;
  const legend = useMemo(
    () =>
      diagram &&
      used.size > 0 && (
        <div className="chord-legend">
          {[...used].map(([name, c]) => {
            const Tag = onCycle ? "button" : "div";
            return (
              <Tag
                key={name}
                className="chord-legend-item"
                {...(onCycle && {
                  type: "button" as const,
                  title: "別の押さえ方に切り替え",
                  onClick: () => onCycle(c),
                })}
              >
                <strong>{name}</strong>
                <ChordDiagram voicing={diagram(c)} />
              </Tag>
            );
          })}
        </div>
      ),
    [used, diagram, onCycle],
  );
  return (
    <div className="chord-sheet" data-testid="chord-sheet">
      {legend}
      {model.rows.map((r) => {
        const from = r * BARS_PER_ROW * bar;
        const to = (r + 1) * BARS_PER_ROW * bar;
        // The bar being played, if in this row.
        let playing = -1;
        for (let b = r * BARS_PER_ROW; b < (r + 1) * BARS_PER_ROW; b++)
          if (
            currentTick !== null &&
            // The pickup bar starts at its first beat, but the play position is
            // floored to the bar, the hidden rests included.
            currentTick >= b * bar &&
            currentTick < (b + 1) * bar
          )
            playing = b;
        // A row shows the selection only on its own ticks. A chord set before a pickup's
        // first beat is selected from the score start's slot, in the first bar, so its
        // tick also lies in the first row.
        const selected =
          selectedTick !== null && selectedTick >= from && selectedTick < to
            ? selectedTick
            : null;
        return (
          <ChordRow
            key={r}
            r={r}
            model={model}
            playing={playing}
            selectedTick={selected}
            onSelect={onSelect}
            diagram={diagram}
          />
        );
      })}
    </div>
  );
}

interface BarProps {
  model: SheetModel;
  selectedTick: number | null;
  onSelect?: (tick: number) => void;
  diagram?: (c: Chord) => Voicing;
}

const ChordRow = memo(function ChordRow({
  r,
  playing,
  ...props
}: BarProps & { r: number; playing: number }) {
  return (
    <div className="chord-row">
      {Array.from({ length: BARS_PER_ROW }, (_, k) => r * BARS_PER_ROW + k)
        .filter((b) => b < props.model.bars)
        .map((b) => chordBar(b, b === playing, props))}
    </div>
  );
});

/** The ticks of a bar's slots in order: its start, each later beat and each chord. */
function barSlots(
  model: SheetModel,
  b: number,
  barStart: number,
  barEnd: number,
) {
  const { beat, bar, chordTicks } = model;
  const slots = [barStart];
  let next = bound(chordTicks, barStart, true);
  const end = bound(chordTicks, barEnd, true);
  const add = (tick: number) => {
    if (tick !== slots[slots.length - 1]) slots.push(tick);
  };
  for (let i = 0; i < model.p.beats; i++) {
    const tick = b * bar + i * beat;
    if (tick <= barStart) continue;
    while (next < end && chordTicks[next] <= tick) add(chordTicks[next++]);
    add(tick);
  }
  while (next < end) add(chordTicks[next++]);
  return slots;
}

function chordBar(
  b: number,
  playing: boolean,
  { model, selectedTick, onSelect, diagram }: BarProps,
) {
  const {
    p,
    beat,
    bar,
    first,
    nameOf,
    showPositions,
    at,
    analysed,
    sounding,
    sections,
    lyrics,
  } = model;
  const barStart = Math.max(first, b * bar);
  const barEnd = (b + 1) * bar;
  const slots = barSlots(model, b, barStart, barEnd);
  const section = sections.get(b);
  const words = lyrics.get(b);
  return (
    <div
      className={`chord-bar ${playing ? "playing" : ""} ${
        words ? "has-lyrics" : ""
      }`}
      key={b}
    >
      <span className="bar-number">
        {p.pickup_ticks ? b || "弱起" : b + 1}
        {section && <span className="bar-section">{section}</span>}
      </span>
      {slots.map((tick, i) => {
        // A chord set before a pickup's first beat has no slot of its own.
        // It is written at the score start, as the MusicXML export does,
        // and selecting it edits that chord.
        const early =
          tick === first && !at.has(tick) ? sounding(tick) : undefined;
        const chord = at.get(tick) ?? early;
        const target = early?.tick ?? tick;
        const carried =
          i === 0 && !chord && tick < analysed ? sounding(tick) : undefined;
        const label = chord ?? carried;
        const Tag = onSelect ? "button" : "span";
        const position = scorePosition(p, tick);
        return (
          <Tag
            key={tick}
            style={{
              flexGrow: ((slots[i + 1] ?? barEnd) - tick) / beat,
            }}
            title={position}
            className={`chord-slot ${carried ? "carried" : ""} ${
              selectedTick === target ? "selected" : ""
            }`}
            {...(onSelect && {
              type: "button" as const,
              // The name says the chord too: a label replaces the shown text.
              "aria-label": `${position}のコード ${
                label ? nameOf(label) : "なし"
              }`,
              "aria-pressed": selectedTick === target,
              onClick: () => onSelect(target),
            })}
          >
            {chord && diagram && (
              <ChordDiagram voicing={diagram(chord)} size={0.6} />
            )}
            {label ? nameOf(label) : ""}
            {chord && showPositions && (
              <small className="chord-position" aria-hidden="true">
                {Number(beatNumber(p, tick).toFixed(3))}拍
              </small>
            )}
          </Tag>
        );
      })}
      {words && <span className="bar-lyrics">{words}</span>}
    </div>
  );
}
