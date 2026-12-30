import { ListMusic } from "lucide-react";
import { usePlayhead } from "./playhead";
import { practiceSummary, type Playlist } from "./playlists";
import { timeLabel } from "./types";
import type { Song } from "./Library";

/**
 * The setlist being played, beside the player: where in it the song is, what comes next,
 * how long is left, and every song to switch to without leaving the player.
 */
export function SetlistPanel({
  list,
  current,
  next,
  songs,
  missing,
  busy,
  onOpen,
  onNormalize,
}: {
  list: Playlist;
  current: string;
  /** The song that follows by itself, if any: after skipping missing ones, or by looping. */
  next?: string;
  songs: Map<string, Song> | null;
  missing: ReadonlySet<string>;
  busy: boolean;
  onOpen: (root: string) => void;
  /** Turns 音量を揃える on or off. */
  onNormalize: (on: boolean) => void;
}) {
  const rows = list.items.map((item) => {
    const song = songs?.get(item.root);
    return {
      root: item.root,
      title: song?.title ?? item.title,
      duration: song?.duration_sec ?? item.duration_sec,
      missing: missing.has(item.root),
      practice: item.practice && practiceSummary(item.practice),
    };
  });
  const index = rows.findIndex((row) => row.root === current);
  const later = rows
    .slice(index + 1)
    .reduce((n, row) => n + (row.missing ? 0 : row.duration), 0);
  return (
    <section className="setlist-panel" aria-label="再生中のプレイリスト">
      <div className="inspector-title">
        <ListMusic size={16} />
        <h2>{list.name}</h2>
        <span className="setlist-position">
          {index + 1} / {rows.length}
        </span>
      </div>
      <Remaining
        duration={rows[index]?.duration ?? 0}
        later={later}
        next={rows.find((row) => row.root === next)?.title}
      />
      <label className="check setlist-normalize">
        <input
          type="checkbox"
          checked={list.normalize === true}
          onChange={(e) => onNormalize(e.target.checked)}
        />
        音量を揃える
      </label>
      <ol className="setlist-songs">
        {rows.map((row, i) => (
          <li
            key={row.root}
            className={row.root === current ? "current" : ""}
            aria-current={row.root === current ? "true" : undefined}
          >
            <button
              disabled={row.missing || busy || row.root === current}
              onClick={() => onOpen(row.root)}
            >
              <span className="playlist-index">{i + 1}</span>
              <span className="setlist-title">
                {row.title}
                {row.root === next && <small className="next-tag">次</small>}
                {row.missing && <small>見つかりません</small>}
                {row.practice && (
                  <small className="practice-summary">{row.practice}</small>
                )}
              </span>
              <span className="setlist-duration">
                {row.missing ? "—" : timeLabel(row.duration)}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Time left in the setlist from the playhead; re-renders once a second. */
function Remaining({
  duration,
  later,
  next,
}: {
  duration: number;
  later: number;
  next?: string;
}) {
  const left = usePlayhead((t) => Math.ceil(Math.max(0, duration - t)));
  return (
    <p className="setlist-status">
      残り {timeLabel(left + later)}
      {next && <> · 次は「{next}」</>}
    </p>
  );
}
