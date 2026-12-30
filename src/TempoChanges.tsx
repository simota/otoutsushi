import { useRef, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import {
  beatNumber,
  measureNumber,
  scorePosition,
  scoreStart,
  seconds,
  ticks,
  type Project,
} from "./types";

export function TempoChanges({
  project,
  getPosition,
  onChange,
}: {
  project: Project;
  getPosition: () => number;
  onChange: (map: Project["tempo_map"]) => Promise<boolean>;
}) {
  const [draft, setDraft] = useState<{
    originalTick: number | null;
    measure: string;
    beat: string;
    bpm: string;
  } | null>(null);
  const [error, setError] = useState("");
  const addButton = useRef<HTMLButtonElement>(null);
  const beatTicks = 1920 / project.beat_type;
  const barTicks = project.beats * beatTicks;
  const label = (tick: number) => scorePosition(project, tick);
  const firstMeasure = project.pickup_ticks ? 0 : 1;

  function edit(tick: number, bpm: number, originalTick: number | null) {
    setError("");
    setDraft({
      originalTick,
      measure: String(measureNumber(project, tick)),
      beat: String(beatNumber(project, tick)),
      bpm: String(bpm),
    });
  }
  function close() {
    setDraft(null);
    setError("");
    requestAnimationFrame(() => addButton.current?.focus());
  }
  async function apply() {
    if (!draft) return;
    const measure = Number(draft.measure);
    const beat = Number(draft.beat);
    const bpm = Number(draft.bpm);
    if (
      // Number("") is 0, a real measure when the song has a pickup.
      !draft.measure.trim() ||
      !Number.isInteger(measure) ||
      measure < firstMeasure ||
      !draft.beat ||
      !Number.isFinite(beat) ||
      beat < 1 ||
      beat >= project.beats + 1
    ) {
      setError(
        `小節は${firstMeasure}以上の整数、拍は1以上・${project.beats + 1}未満で指定してください。${firstMeasure === 0 ? "弱起は0小節です。" : ""}`,
      );
      return;
    }
    if (!Number.isFinite(bpm) || bpm < 30 || bpm > 300) {
      setError("BPMは30〜300で指定してください。");
      return;
    }
    const tick = Math.round(
      (measure - firstMeasure) * barTicks + (beat - 1) * beatTicks,
    );
    const map = project.tempo_map.filter(
      (point) => point.tick !== draft.originalTick,
    );
    if (
      tick <= 0 ||
      tick > 2_937_600 ||
      seconds({ ...project, tempo_map: map }, tick) >= project.duration_sec
    ) {
      setError(
        "曲頭より後、音声の終わりより前の位置を指定してください。曲頭は上のBPMで変更できます。",
      );
      return;
    }
    if (
      project.tempo_map.some(
        (point) => point.tick === tick && point.tick !== draft.originalTick,
      )
    ) {
      setError("この位置にはテンポ変更があります。一覧から編集してください。");
      return;
    }
    if (map.length >= 1000) {
      setError("テンポ変更は999か所までです。不要な変更を削除してください。");
      return;
    }
    map.push({ tick, bpm });
    map.sort((a, b) => a.tick - b.tick);
    if (await onChange(map)) close();
  }

  return (
    <section className="tempo-changes" aria-label="曲中のテンポ変更">
      <p className="hint">
        BPMは四分音符基準です。変更すると発音時刻を保って譜面を更新します。
      </p>
      <ul aria-label="テンポ変更の一覧">
        {project.tempo_map.slice(1).map((point) => (
          <li key={point.tick}>
            <button
              type="button"
              className="tempo-point"
              aria-label={`${label(point.tick)}のテンポを編集`}
              onClick={() => edit(point.tick, point.bpm, point.tick)}
            >
              <span>{label(point.tick)}</span>
              {point.tick < scoreStart(project) && (
                <span>省略した休符の範囲</span>
              )}
              <strong>♩ = {point.bpm}</strong>
            </button>
            <button
              type="button"
              className="tempo-delete"
              aria-label={`${label(point.tick)}のテンポ変更を削除`}
              onClick={async () => {
                if (
                  await onChange(
                    project.tempo_map.filter((p) => p.tick !== point.tick),
                  )
                )
                  close();
              }}
            >
              <Trash2 size={14} />
            </button>
          </li>
        ))}
      </ul>
      {!draft && (
        <button
          type="button"
          className="button full"
          ref={addButton}
          onClick={() => {
            const tick = Math.max(
              Math.max(beatTicks, scoreStart(project)),
              Math.round(ticks(project, getPosition()) / beatTicks) * beatTicks,
            );
            const bpm = [...project.tempo_map]
              .reverse()
              .find((p) => p.tick <= tick)!.bpm;
            edit(tick, bpm, null);
          }}
        >
          <Plus size={14} />
          テンポ変化を追加
        </button>
      )}
      {draft && (
        <form
          className="tempo-form"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            void apply();
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
              close();
            }
          }}
        >
          <div className="tuning-grid">
            <label className="field">
              <span>変更する小節</span>
              <input
                type="number"
                min={firstMeasure}
                step="1"
                autoFocus
                value={draft.measure}
                onChange={(event) => {
                  setError("");
                  setDraft({ ...draft, measure: event.target.value });
                }}
              />
            </label>
            <label className="field">
              <span>変更する拍</span>
              <input
                type="number"
                min="1"
                step="any"
                value={draft.beat}
                onChange={(event) => {
                  setError("");
                  setDraft({ ...draft, beat: event.target.value });
                }}
              />
            </label>
          </div>
          <label className="field">
            <span>変更後のBPM</span>
            <input
              type="number"
              min="30"
              max="300"
              step="0.1"
              value={draft.bpm}
              onChange={(event) => {
                setError("");
                setDraft({ ...draft, bpm: event.target.value });
              }}
            />
          </label>
          {error && (
            <p role="alert" className="tempo-error">
              {error}
            </p>
          )}
          <div className="tempo-actions">
            <button type="submit" className="button primary">
              {draft.originalTick === null ? "追加" : "適用"}
            </button>
            <button type="button" className="button" onClick={close}>
              キャンセル
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
