// The chord sheet as rendered before its chord lookups used binary search, kept so
// ChordSheet.reference.test.ts can check the indexed version gives the same markup.
import { barAnnotations } from "./ChordSheet";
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

export function ReferenceChordSheet({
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
  const beat = (480 * 4) / p.beat_type;
  const bar = beat * p.beats;
  const first = scoreStart(p);
  const nameOf = (c: Chord) =>
    degree ? degreeName(c, p.key_fifths) : chordName(c, p.key_fifths, offset);
  const chords = [...p.chords].sort((a, b) => a.tick - b.tick);
  const showPositions = chords.some((c) => c.tick % beat !== 0);
  const last = Math.max(
    ticks(p, p.duration_sec),
    ...chords.map((c) => c.tick + beat),
  );
  const bars = Math.max(1, Math.ceil(last / bar));
  const at = new Map(chords.map((c) => [c.tick, c]));
  // A chord is not carried into bars that were never analysed.
  const analysed = Math.max(
    ticks(p, Number(p.analysis.range_end_sec ?? p.duration_sec)),
    ...p.tracks.flatMap((t) =>
      t.notes.map((n) => n.start_tick + n.duration_tick),
    ),
  );
  const sounding = (tick: number) => {
    let found: Chord | undefined;
    for (const c of chords) if (c.tick <= tick) found = c;
    return found;
  };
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
  return (
    <div className="chord-sheet" data-testid="chord-sheet">
      {diagram && used.size > 0 && (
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
      )}
      {rows.map((r) => (
        <div className="chord-row" key={r}>
          {Array.from({ length: BARS_PER_ROW }, (_, k) => r * BARS_PER_ROW + k)
            .filter((b) => b < bars)
            .map((b) => {
              const barStart = Math.max(first, b * bar);
              const barEnd = (b + 1) * bar;
              const slots = [
                ...new Set([
                  barStart,
                  ...Array.from(
                    { length: p.beats },
                    (_, i) => b * bar + i * beat,
                  ).filter((tick) => tick > barStart),
                  ...chords
                    .filter((c) => c.tick >= barStart && c.tick < barEnd)
                    .map((c) => c.tick),
                ]),
              ].sort((a, b) => a - b);
              const playing =
                currentTick !== null &&
                // The pickup bar starts at its first beat, but the play position is
                // floored to the bar, the hidden rests included.
                currentTick >= b * bar &&
                currentTick < barEnd;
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
                      tick === first && !at.has(tick)
                        ? sounding(tick)
                        : undefined;
                    const chord = at.get(tick) ?? early;
                    const target = early?.tick ?? tick;
                    const carried =
                      i === 0 && !chord && tick < analysed
                        ? sounding(tick)
                        : undefined;
                    const label = chord ?? carried;
                    const Tag = onSelect ? "button" : "span";
                    return (
                      <Tag
                        key={tick}
                        style={{
                          flexGrow: ((slots[i + 1] ?? barEnd) - tick) / beat,
                        }}
                        title={scorePosition(p, tick)}
                        className={`chord-slot ${carried ? "carried" : ""} ${
                          selectedTick === target ? "selected" : ""
                        }`}
                        {...(onSelect && {
                          type: "button" as const,
                          // The name says the chord too: a label replaces the shown text.
                          "aria-label": `${scorePosition(p, tick)}のコード ${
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
            })}
        </div>
      ))}
    </div>
  );
}
