import { Check, Trash2 } from "lucide-react";
import { needsReview } from "./bulkEdit";
import { NumberField } from "./fields";
import { NOTE_KEYS_HINT } from "./noteKeys";
import { TechniqueEditor } from "./TechniqueEditor";
import {
  DRUMS,
  NOTE_VALUES,
  fretted,
  noteName,
  timeLabel,
  type Note,
  type Track,
} from "./types";

/** The strings and frets that can play `note` on `track`, with its capo. */
export function fingeringChoices(note: Note, track: Track) {
  return track.tuning
    .map((pitch, index) => ({
      string: index + 1,
      fret: note.pitch - pitch - track.capo,
    }))
    .filter((v) => v.fret >= 0 && v.fret <= track.max_fret - track.capo);
}

/** The selected note's pitch, timing, fingering and techniques, and its removal. */
export function NoteEditor({
  note,
  track,
  onEdit,
  onDelete,
}: {
  note: Note;
  track: Track;
  /** False, or a promise of false, when the song refused the change. */
  onEdit: (values: Partial<Note>) => boolean | Promise<boolean>;
  onDelete: () => void;
}) {
  const alternatives = fingeringChoices(note, track);
  return (
    <>
      <div className="selected-pitch">
        {noteName(note.pitch, track.instrument)}
        <small>
          {timeLabel(note.onset_sec)} · {note.onset_sec.toFixed(2)}s
        </small>
      </div>
      {note.warning && <p className="hint warning-text">{note.warning}</p>}
      {needsReview(note) &&
        (!fretted(track.instrument) || note.string !== null) && (
          <button
            className="button secondary full"
            onClick={() => onEdit({ warning: null })}
          >
            <Check size={14} />
            この音を確認済みにする
          </button>
        )}
      {track.instrument === "drums" ? (
        <label className="field">
          <span>打楽器</span>
          <select
            value={note.pitch}
            onChange={(e) =>
              onEdit({
                pitch: Number(e.target.value),
              })
            }
          >
            {Object.entries(DRUMS).map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </label>
      ) : (
        <NumberField
          key={`pitch-${note.id}`}
          label="実音（MIDI）"
          value={note.pitch}
          min={23}
          max={100}
          onChange={(pitch) => onEdit({ pitch })}
        />
      )}
      <NumberField
        key={`start-${note.id}`}
        label="開始（四分音符＝1拍）"
        value={note.start_tick / 480}
        min={0}
        step={1 / 24}
        onChange={(v) =>
          onEdit({
            start_tick: Math.round(v * 24) * 20,
          })
        }
      />
      <label className="field">
        <span>音価</span>
        <select
          value={note.duration_tick}
          onChange={(e) =>
            onEdit({
              duration_tick: Number(e.target.value),
            })
          }
        >
          {NOTE_VALUES.some(
            ([value]) => value === note.duration_tick,
          ) ? null : (
            <option value={note.duration_tick}>
              {note.duration_tick / 480}拍
            </option>
          )}
          {NOTE_VALUES.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {fretted(track.instrument) && (
        <>
          <label className="field">
            <span>運指の候補</span>
            <select
              value={note.string ? `${note.string}:${note.fret}` : ""}
              onChange={(e) => {
                const [string, fret] = e.target.value.split(":").map(Number);
                onEdit({
                  string,
                  fret,
                  locked: true,
                });
              }}
            >
              <option value="" disabled>
                運指未解決
              </option>
              {alternatives.map((v) => (
                <option key={v.string} value={`${v.string}:${v.fret}`}>
                  {v.string}弦・{v.fret}フレット
                </option>
              ))}
            </select>
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={note.locked}
              // Only a chosen string and fret can be fixed.
              disabled={!note.string && !note.locked}
              onChange={(e) =>
                onEdit({
                  locked: e.target.checked,
                })
              }
            />
            運指を固定
          </label>
          <TechniqueEditor
            note={note}
            notes={track.notes}
            onChange={(values) => onEdit(values)}
          />
        </>
      )}
      <button className="button danger full" onClick={onDelete}>
        <Trash2 size={14} />
        音符を削除
      </button>
      <details className="note-keys">
        <summary>キー操作</summary>
        <dl>
          {NOTE_KEYS_HINT.filter(
            ([keys]) => fretted(track.instrument) || !/^[HBV↑]/.test(keys),
          ).map(([keys, label]) => (
            <div key={keys}>
              <dt>{keys}</dt>
              <dd>{label}</dd>
            </div>
          ))}
        </dl>
      </details>
    </>
  );
}
