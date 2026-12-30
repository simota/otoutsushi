import type { Note } from "./types";
import { BENDS, linkTarget, techniqueChange } from "./techniques";

/**
 * The selected fretted note's playing techniques: how it joins the next note on its
 * string, a bend, and the marks on the note itself. Each change is one undoable edit.
 */
export function TechniqueEditor({
  note,
  notes,
  onChange,
}: {
  note: Note;
  notes: readonly Note[];
  onChange: (values: Partial<Note>) => void;
}) {
  const target = linkTarget(notes, note);
  return (
    <fieldset className="techniques" aria-label="奏法">
      <legend>奏法</legend>
      <label className="field">
        <span>次の音へのつなぎ</span>
        <select
          value={note.link ?? ""}
          onChange={(e) =>
            onChange({
              link: (e.target.value || null) as Note["link"],
            })
          }
        >
          <option value="">なし（弾き直す）</option>
          <option value="legato">ハンマリング／プリング</option>
          <option value="slide">スライド</option>
        </select>
      </label>
      {note.link && (
        <p className={`hint ${target ? "" : "warning-text"}`}>
          {target
            ? `${note.link === "slide" ? "スライド" : target.pitch > note.pitch ? "ハンマリング（H）" : "プリング（P）"}で次の${target.string}弦${target.fret}フレットへつなぎます`
            : "同じ弦の1拍以内に、違う高さの次の音がないため表示しません。運指や次の音を確認してください"}
        </p>
      )}
      <label className="field">
        <span>ベンド</span>
        <select
          value={note.bend ?? 0}
          disabled={Boolean(note.dead)}
          onChange={(e) => onChange({ bend: Number(e.target.value) })}
        >
          {BENDS.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {(
        [
          ["vibrato", "ビブラート"],
          ["palm_mute", "ブリッジミュート（P.M.）"],
          ["dead", "ブラッシング（×・音程のないミュート音）"],
        ] as const
      ).map(([key, label]) => (
        <label key={key} className="check">
          <input
            type="checkbox"
            checked={Boolean(note[key])}
            onChange={(e) =>
              onChange(techniqueChange(note, key, e.target.checked))
            }
          />
          {label}
        </label>
      ))}
    </fieldset>
  );
}
