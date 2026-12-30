import { useEffect, useId, useState } from "react";
import type { PracticeSettings } from "./playlists";
import {
  lapsToNextStep,
  trainerRate,
  validTrainer,
  type Trainer,
} from "./trainer";

/** Saves the mixer and the gap before this song to its place in the setlist. */
export function PracticeSave({
  saved,
  countIn,
  disabled,
  onSave,
  onClear,
}: {
  saved?: PracticeSettings;
  countIn: boolean;
  disabled: boolean;
  onSave: (gap: PracticeSettings["gap"]) => void;
  onClear: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [seconds, setSeconds] = useState("0");
  const [count, setCount] = useState(false);
  const valid = /^\d+$/.test(seconds) && Number(seconds) <= 10;
  const hint = useId();
  if (open && !disabled)
    return (
      <div className="practice-save">
        <label className="field">
          <span>曲間（秒）</span>
          <input
            aria-label="曲間（秒）"
            type="number"
            min={0}
            max={10}
            step={1}
            value={seconds}
            aria-invalid={valid ? undefined : true}
            aria-describedby={valid ? undefined : hint}
            onChange={(e) => setSeconds(e.target.value)}
          />
          {!valid && (
            <small id={hint} className="field-error">
              0〜10の整数を入力してください
            </small>
          )}
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={count}
            onChange={(e) => setCount(e.target.checked)}
          />
          カウントイン
        </label>
        <div className="practice-actions">
          <button
            className="button primary"
            disabled={!valid}
            onClick={() => {
              onSave({ seconds: Number(seconds), countIn: count });
              setOpen(false);
            }}
          >
            設定を保存
          </button>
          <button className="button" onClick={() => setOpen(false)}>
            キャンセル
          </button>
        </div>
      </div>
    );
  return (
    <div className="practice-save">
      <button
        className="button"
        disabled={disabled}
        title={
          disabled
            ? "セットリストから再生している曲で保存できます"
            : "今のミキサーと曲間を、セットリストのこの曲に保存します"
        }
        onClick={() => {
          setSeconds(String(saved?.gap.seconds ?? 0));
          setCount(countIn);
          setOpen(true);
        }}
      >
        この曲の設定を保存
      </button>
      {saved && !disabled && (
        <button className="text-button" onClick={onClear}>
          保存した設定を消す
        </button>
      )}
    </div>
  );
}

/** The speeds the trainer offers, 0.5× to 1.5×. */
const TRAINER_RATES = Array.from({ length: 21 }, (_, i) =>
  Number((0.5 + i * 0.05).toFixed(2)),
);
export function TrainerPanel({
  trainer,
  training,
  laps,
  rate,
  disabled,
  onStart,
  onStop,
}: {
  trainer: Trainer;
  training: boolean;
  laps: number;
  rate: number;
  disabled: boolean;
  onStart: (t: Trainer) => void;
  onStop: () => void;
}) {
  const [draft, setDraft] = useState(trainer);
  const field = (
    label: string,
    key: keyof Trainer,
    options: number[],
    format: (v: number) => string,
  ) => (
    <label className="field">
      <span>{label}</span>
      <select
        value={draft[key]}
        disabled={training}
        onChange={(e) =>
          setDraft(validTrainer({ ...draft, [key]: Number(e.target.value) }))
        }
      >
        {options.map((v) => (
          <option key={v} value={v}>
            {format(v)}
          </option>
        ))}
      </select>
    </label>
  );
  const next = lapsToNextStep(trainer, laps);
  return (
    <div className="dropdown trainer-panel">
      <p className="trainer-title">段階練習</p>
      <p className="hint">
        ループを繰り返すたびに速度を上げます。選択範囲がなければ曲全体をループします。
      </p>
      {field("開始速度", "start", TRAINER_RATES, (v) => `${v.toFixed(2)}×`)}
      {field(
        "目標速度",
        "target",
        TRAINER_RATES.filter((v) => v >= draft.start),
        (v) => `${v.toFixed(2)}×`,
      )}
      {field(
        "上げ幅",
        "step",
        [0.01, 0.02, 0.05, 0.1],
        (v) => `+${v.toFixed(2)}`,
      )}
      {field("上げる間隔", "every", [1, 2, 3, 4, 5, 6, 8], (v) => `${v}回ごと`)}
      <p className="trainer-progress" aria-live="polite">
        {training
          ? next === null
            ? `${laps}回目まで終了・目標の${rate.toFixed(2)}×で練習中`
            : `${laps}回終了・${rate.toFixed(2)}×（あと${next}回で${trainerRate(
                trainer,
                laps + next,
              ).toFixed(2)}×）`
          : "速度を手で変えると終了します"}
      </p>
      {training ? (
        <button className="button" onClick={onStop}>
          段階練習を終了
        </button>
      ) : (
        <button
          className="button primary"
          disabled={disabled}
          onClick={() => onStart(draft)}
        >
          {draft.start.toFixed(2)}×から始める
        </button>
      )}
    </div>
  );
}
/** Seconds left before the next song of the setlist starts by itself. */
export function GapCountdown({ until }: { until: number }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(timer);
  }, []);
  return (
    <span className="gap-countdown" aria-hidden="true">
      次の曲まで {Math.max(1, Math.ceil((until - now) / 1000))}秒
    </span>
  );
}
