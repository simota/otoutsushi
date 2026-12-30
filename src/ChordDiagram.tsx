import type { Voicing } from "./voicings";

const FRETS = 5;

/** The tallest a diagram of this size gets: one with its first fret named above it. */
export function chordDiagramHeight(size = 1) {
  return (10 + 7 * 5 + 4) * size;
}

/**
 * Horizontal chord box, as in Japanese songbooks: nut on the left, frets to the right,
 * 1st string on top and 6th at the bottom.
 */
export function ChordDiagram({
  voicing,
  size = 1,
}: {
  voicing: Voicing;
  size?: number;
}) {
  const fretted = voicing.frets.filter((f) => f > 0);
  const first = Math.max(...fretted, 0) <= FRETS ? 1 : Math.min(...fretted);
  const stringGap = 7 * size;
  const fretGap = 10 * size;
  const left = 9 * size;
  const top = (first > 1 ? 10 : 4) * size;
  const width = left + fretGap * FRETS + 3 * size;
  const height = top + stringGap * 5 + 4 * size;
  // Voicing index 0 is the 6th string, drawn at the bottom.
  const y = (s: number) => top + (5 - s) * stringGap;
  const x = (fret: number) => left + (fret - first + 0.5) * fretGap;
  const barreStrings = voicing.frets.flatMap((f, s) =>
    f === voicing.barre ? [s] : [],
  );
  return (
    <svg
      className="chord-diagram"
      viewBox={`0 0 ${width} ${height}`}
      width={width}
      height={height}
      aria-hidden="true"
    >
      {first === 1 ? (
        <rect
          x={left - 2 * size}
          y={y(5)}
          width={2 * size}
          height={stringGap * 5}
        />
      ) : (
        <text
          x={x(first)}
          y={top - 3 * size}
          fontSize={7 * size}
          textAnchor="middle"
        >
          {first}
        </text>
      )}
      {Array.from({ length: FRETS + 1 }, (_, i) => (
        <line
          key={`f${i}`}
          x1={left + i * fretGap}
          x2={left + i * fretGap}
          y1={y(5)}
          y2={y(0)}
        />
      ))}
      {Array.from({ length: 6 }, (_, s) => (
        <line
          key={`s${s}`}
          x1={left}
          x2={left + FRETS * fretGap}
          y1={y(s)}
          y2={y(s)}
        />
      ))}
      {voicing.barre !== null && barreStrings.length > 1 && (
        <rect
          className="barre"
          x={x(voicing.barre) - 2.5 * size}
          y={y(Math.max(...barreStrings)) - 2.5 * size}
          width={5 * size}
          height={
            y(Math.min(...barreStrings)) -
            y(Math.max(...barreStrings)) +
            5 * size
          }
          rx={2.5 * size}
        />
      )}
      {voicing.frets.map((f, s) =>
        f < 0 ? (
          <text
            key={s}
            x={left - 5.5 * size}
            y={y(s) + 2 * size}
            fontSize={6 * size}
            textAnchor="middle"
          >
            ×
          </text>
        ) : f === 0 ? (
          <circle
            key={s}
            className="open"
            cx={left - 5.5 * size}
            cy={y(s)}
            r={2 * size}
          />
        ) : (
          <circle key={s} cx={x(f)} cy={y(s)} r={2.6 * size} />
        ),
      )}
    </svg>
  );
}
