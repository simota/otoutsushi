import { capoOptions, capoSuggestions } from "./capo";
import type { Project, Track } from "./types";

const percent = (share: number) => `${Math.round(share * 100)}%`;

/**
 * Capo positions that let the song's chords be played with more open shapes, for the
 * selected guitar part, with a button to set one. Shows nothing when chords cannot be
 * named as shapes on the part.
 */
export function CapoAdvice({
  project,
  track,
  busy,
  onApply,
}: {
  project: Project;
  track: Track;
  busy: boolean;
  onApply: (capo: number) => void;
}) {
  const options = capoOptions(project, track);
  if (!options) return null;
  const now = options.find((o) => o.capo === track.capo);
  const suggestions = capoSuggestions(options, track.capo);
  return (
    <div className="capo-advice" data-testid="capo-advice">
      <p className="hint">
        コードの押さえ方：開放形
        {now ? percent(now.open) : "—"}
        {now?.hard.length
          ? `（セーハなど：${now.hard.slice(0, 4).join("・")}${now.hard.length > 4 ? "…" : ""}）`
          : ""}
      </p>
      {suggestions.length > 0 ? (
        <ul aria-label="カポの提案">
          {suggestions.map((o) => (
            <li key={o.capo}>
              <span>
                <strong>カポ{o.capo || "なし"}</strong>
                {o.shapes.slice(0, 5).join(" ")}
                {o.shapes.length > 5 ? " …" : ""}
                <small>
                  開放形 {percent(o.open)}
                  {o.unplayable > (now?.unplayable ?? 0) &&
                    `・${o.unplayable - (now?.unplayable ?? 0)}音は届かなくなります`}
                </small>
              </span>
              <button
                className="text-button"
                disabled={busy}
                aria-label={`カポ${o.capo || "なし"}にする`}
                onClick={() => onApply(o.capo)}
              >
                適用
              </button>
            </li>
          ))}
        </ul>
      ) : (
        now && (
          <p className="hint">
            {now.open >= 1 - 1e-9
              ? "すべてのコードを開放形で押さえられます。"
              : "これより開放形が増えるカポの位置はありません。"}
          </p>
        )
      )}
    </div>
  );
}
