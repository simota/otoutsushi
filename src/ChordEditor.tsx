import { Trash2 } from "lucide-react";
import {
  QUALITIES,
  chordName,
  rootName,
  scorePosition,
  type Chord,
  type Project,
} from "./types";

/**
 * The chord on the selected beat of the chord chart: its root and kind, chosen as the
 * chart names them (`offset` semitones below the sounding chord), and its removal.
 */
export function ChordEditor({
  project,
  tick,
  offset,
  onEdit,
}: {
  project: Project;
  tick: number;
  offset: number;
  /** New values for the beat's chord, or null to remove it. */
  onEdit: (values: Partial<Chord> | null) => void;
}) {
  const chordAt = project.chords.find((c) => c.tick === tick);
  return (
    <>
      <div className="selected-pitch">
        {chordAt ? chordName(chordAt, project.key_fifths, offset) : "—"}
        <small>{scorePosition(project, tick)}</small>
      </div>
      <label className="field">
        <span>ルート</span>
        <select
          value={chordAt ? (((chordAt.root - offset) % 12) + 12) % 12 : ""}
          onChange={(e) =>
            onEdit(
              e.target.value === ""
                ? null
                : {
                    root: (Number(e.target.value) + offset + 120) % 12,
                  },
            )
          }
        >
          <option value="">なし</option>
          {Array.from({ length: 12 }, (_, r) => (
            <option key={r} value={r}>
              {rootName(r, offset ? 0 : project.key_fifths)}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>種類</span>
        <select
          value={chordAt?.quality ?? ""}
          disabled={!chordAt}
          onChange={(e) =>
            onEdit({
              quality: e.target.value as Chord["quality"],
            })
          }
        >
          {QUALITIES.map((q) => (
            <option key={q} value={q}>
              {q || "メジャー"}
            </option>
          ))}
        </select>
      </label>
      {chordAt && (
        <button className="button danger full" onClick={() => onEdit(null)}>
          <Trash2 size={14} />
          コードを削除
        </button>
      )}
    </>
  );
}
