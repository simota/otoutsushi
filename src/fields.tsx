import { useEffect, useId, useState } from "react";
import { pitchName, standardTuning, tuningPresets, type Track } from "./types";

/** A part's tuning: a preset, or each string's pitch. */
export function TuningFields({
  instrument,
  value,
  onChange,
}: {
  instrument: Track["instrument"];
  value: number[];
  onChange: (pitches: number[]) => void;
}) {
  const presets = tuningPresets(instrument, value.length);
  const std = standardTuning(instrument, value.length);
  const preset = presets.findIndex((t) => t.pitches.join() === value.join());
  return (
    <>
      <label className="field">
        <span>チューニング</span>
        <select
          value={preset}
          onChange={(e) => {
            const chosen = presets[Number(e.target.value)];
            if (chosen) onChange(chosen.pitches);
          }}
        >
          {preset < 0 && <option value={-1}>カスタム</option>}
          {presets.map((t, i) => (
            <option key={t.label} value={i}>
              {t.label}
            </option>
          ))}
        </select>
      </label>
      <div className="tuning-grid">
        {value.map((pitch, i) => {
          const choices = Array.from({ length: 13 }, (_, k) => std[i] - 7 + k);
          if (!choices.includes(pitch)) choices.push(pitch);
          return (
            <label className="field" key={i}>
              <span>{i + 1}弦</span>
              <select
                value={pitch}
                onChange={(e) =>
                  onChange(
                    value.map((v, j) => (j === i ? Number(e.target.value) : v)),
                  )
                }
              >
                {choices
                  .sort((a, b) => b - a)
                  .map((c) => (
                    <option key={c} value={c}>
                      {pitchName(c, true)}
                    </option>
                  ))}
              </select>
            </label>
          );
        })}
      </div>
    </>
  );
}

export function NumberField({
  label,
  value,
  onChange,
  min,
  max,
  step = 1,
}: {
  label: string;
  value: number;
  /** False, or a promise of false, when the song rejected the number. */
  onChange: (n: number) => void | boolean | Promise<boolean>;
  min?: number;
  max?: number;
  step?: number | "any";
}) {
  const [text, setText] = useState(String(value));
  // Why the text was not accepted; the text stays so it can be corrected.
  const [problem, setProblem] = useState("");
  const hint = useId();
  // Bumped once the song has answered a change, to show what it kept.
  const [answered, setAnswered] = useState(0);
  useEffect(() => {
    setText(String(value));
    setProblem("");
  }, [value, answered]);
  const shown = (n: number) => String(Number(n.toFixed(2)));
  const range =
    min !== undefined && max !== undefined
      ? `${shown(min)}〜${shown(max)}の`
      : min !== undefined
        ? `${shown(min)}以上の`
        : max !== undefined
          ? `${shown(max)}以下の`
          : "";
  return (
    <label className="field">
      <span>{label}</span>
      <input
        aria-label={label}
        type="number"
        min={min}
        max={max}
        step={step}
        value={text}
        aria-invalid={problem ? true : undefined}
        aria-describedby={problem ? hint : undefined}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => {
          const n = Number(text);
          if (
            !text.trim() ||
            !Number.isFinite(n) ||
            (min !== undefined && n < min) ||
            (max !== undefined && n > max)
          ) {
            setProblem(`${range}数値を入力してください`);
            return;
          }
          setProblem("");
          if (n === value) return;
          // A rejected number, or one rounded back to the same value, leaves `value` as
          // it was, so the effect above would never replace the text: it would look
          // applied while the song keeps the old one.
          void Promise.resolve(onChange(n)).then(() =>
            setAnswered((k) => k + 1),
          );
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
          if (e.key === "Escape") {
            setText(String(value));
            setProblem("");
          }
        }}
      />
      {problem && (
        <small id={hint} className="field-error">
          {problem}
        </small>
      )}
    </label>
  );
}
