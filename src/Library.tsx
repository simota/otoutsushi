import { useEffect, useRef, useState } from "react";
import {
  FileAudio,
  FolderOpen,
  MoreHorizontal,
  Plus,
  RotateCw,
  Search,
} from "lucide-react";
import { INSTRUMENT_NAMES, timeLabel, type Track } from "./types";
import type { Playlist } from "./playlists";
import { readPreference, writePreference } from "./preferences";

export interface Song {
  root: string;
  title: string | null;
  duration_sec: number | null;
  instruments: Track["instrument"][];
  modified: number | null;
  status: "ok" | "damaged" | "newer";
}

/** Comparable form of a title: width, case and composition differences removed. */
export function searchKey(text: string) {
  return text.normalize("NFKC").toLowerCase();
}

export function updatedLabel(seconds: number, now = new Date()) {
  const date = new Date(seconds * 1000);
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const days = Math.round((+day(now) - +day(date)) / 86_400_000);
  if (days === 0)
    return `今日 ${date.getHours()}:${String(date.getMinutes()).padStart(2, "0")}`;
  if (days === 1) return "昨日";
  if (days < 365 && date.getFullYear() === now.getFullYear())
    return `${date.getMonth() + 1}月${date.getDate()}日`;
  return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日`;
}

function partsLabel(song: Song) {
  if (song.status === "damaged") return "保存データが破損しています";
  if (song.status === "newer") return "新しいバージョンで作成";
  return song.instruments.length
    ? [...new Set(song.instruments)].map((i) => INSTRUMENT_NAMES[i]).join("・")
    : "未解析";
}

function titleOf(song: Song) {
  return (
    song.title ?? `読めない曲（${song.root.split("/").at(-1)?.slice(0, 8)}）`
  );
}

export const SORTS = {
  updated: "更新日が新しい順",
  title: "曲名順",
  duration: "長さが短い順",
} as const;
export type SongSort = keyof typeof SORTS;
/** Parts to narrow the list to; "none" is a song not yet transcribed. */
export type SongPart = "all" | Track["instrument"] | "none";

/** The songs the list shows: matching the search and part, in the chosen order. */
export function arrangeSongs(
  songs: Song[],
  query: string,
  sort: SongSort,
  part: SongPart,
) {
  const key = searchKey(query.trim());
  const collator = new Intl.Collator("ja", { numeric: true });
  const order: Record<SongSort, (a: Song, b: Song) => number> = {
    updated: (a, b) => (b.modified ?? 0) - (a.modified ?? 0),
    title: (a, b) => collator.compare(titleOf(a), titleOf(b)),
    // Songs without a length (damaged data) go last.
    duration: (a, b) =>
      (a.duration_sec ?? Infinity) - (b.duration_sec ?? Infinity),
  };
  return songs
    .filter((s) => !key || searchKey(titleOf(s)).includes(key))
    .filter((s) =>
      part === "all"
        ? true
        : part === "none"
          ? s.status === "ok" && !s.instruments.length
          : s.instruments.includes(part),
    )
    .sort((a, b) => order[sort](a, b) || (b.modified ?? 0) - (a.modified ?? 0));
}

function storedSort(): SongSort {
  const saved = readPreference("librarySort");
  return saved && saved in SORTS ? (saved as SongSort) : "updated";
}

export function Library({
  songs,
  loading,
  error,
  current,
  busy,
  playlists,
  onOpen,
  onImport,
  onOpenOther,
  onTrash,
  onAddToPlaylist,
  onReload,
}: {
  songs: Song[] | null;
  loading: boolean;
  error: string;
  current: string | undefined;
  busy: boolean;
  playlists: Playlist[];
  onOpen: (root: string) => void;
  onImport: () => void;
  onOpenOther: () => void;
  onTrash: (song: Song) => void;
  onAddToPlaylist: (song: Song, playlist: Playlist) => void;
  onReload: () => void;
}) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<SongSort>(storedSort);
  const [part, setPart] = useState<SongPart>("all");
  function chooseSort(next: SongSort) {
    setSort(next);
    writePreference("librarySort", next);
  }
  const [menu, setMenu] = useState<string | null>(null);
  // A short wait shows nothing; only a slower one gets the placeholder rows.
  const [slow, setSlow] = useState(false);
  const search = useRef<HTMLInputElement>(null);
  useEffect(() => {
    search.current?.focus();
  }, []);
  useEffect(() => {
    if (!loading) return setSlow(false);
    const timer = setTimeout(() => setSlow(true), 150);
    return () => clearTimeout(timer);
  }, [loading]);
  useEffect(() => {
    if (!menu) return;
    const close = (e: KeyboardEvent | MouseEvent) => {
      if (e instanceof KeyboardEvent && e.key !== "Escape") return;
      if (
        e instanceof MouseEvent &&
        (e.target as Element).closest(".song-menu")
      )
        return;
      setMenu(null);
    };
    window.addEventListener("keydown", close);
    window.addEventListener("mousedown", close);
    return () => {
      window.removeEventListener("keydown", close);
      window.removeEventListener("mousedown", close);
    };
  }, [menu]);

  const shown = arrangeSongs(songs ?? [], query, sort, part);
  const narrowed = Boolean(query.trim()) || part !== "all";
  // Parts to offer: those some song has, so a choice never empties the list by itself.
  const parts = (Object.keys(INSTRUMENT_NAMES) as Track["instrument"][]).filter(
    (i) => songs?.some((s) => s.instruments.includes(i)),
  );
  const untranscribed = songs?.some(
    (s) => s.status === "ok" && !s.instruments.length,
  );

  return (
    <section className="library" aria-label="ライブラリ">
      <div className="library-heading">
        <h1>ライブラリ</h1>
        <button className="button" disabled={busy} onClick={onOpenOther}>
          <FolderOpen size={15} />
          その他の場所から開く
        </button>
        <button className="button primary" disabled={busy} onClick={onImport}>
          <Plus size={15} />
          音声を取り込む
        </button>
      </div>
      {error ? (
        <div className="library-message" role="alert">
          <p>{error}</p>
          <button className="button" onClick={onReload}>
            <RotateCw size={14} />
            再読み込み
          </button>
        </div>
      ) : songs && !songs.length ? (
        <div className="library-empty">
          <FileAudio size={32} />
          <h2>まだ曲がありません</h2>
          <p>音声ファイルを取り込むと、パートの分離と採譜を自動で始めます。</p>
          <button className="button primary" disabled={busy} onClick={onImport}>
            <Plus size={15} />
            音声を取り込む
          </button>
          <small>WAV · MP3 · FLAC · M4A　／　20分・500MBまで</small>
        </div>
      ) : (
        <>
          <div className="library-tools">
            <label className="library-search">
              <Search size={15} />
              <input
                ref={search}
                type="search"
                aria-label="曲名で検索"
                placeholder="曲名で検索"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <label className="library-filter">
              <span className="sr-only">パートで絞り込み</span>
              <select
                value={part}
                onChange={(e) => setPart(e.target.value as SongPart)}
              >
                <option value="all">すべてのパート</option>
                {parts.map((i) => (
                  <option key={i} value={i}>
                    {INSTRUMENT_NAMES[i]}を含む
                  </option>
                ))}
                {(untranscribed || part === "none") && (
                  <option value="none">未解析</option>
                )}
              </select>
            </label>
            <label className="library-filter">
              <span className="sr-only">並び順</span>
              <select
                value={sort}
                onChange={(e) => chooseSort(e.target.value as SongSort)}
              >
                {(Object.keys(SORTS) as SongSort[]).map((k) => (
                  <option key={k} value={k}>
                    {SORTS[k]}
                  </option>
                ))}
              </select>
            </label>
            <span className="library-count" aria-live="polite">
              {songs
                ? narrowed
                  ? `${shown.length} / ${songs.length}曲`
                  : `${songs.length}曲`
                : ""}
            </span>
          </div>
          {!songs ? (
            slow && (
              <ul className="song-list" aria-busy="true">
                {[0, 1, 2].map((i) => (
                  <li key={i} className="song-row placeholder" />
                ))}
              </ul>
            )
          ) : shown.length ? (
            <ul className="song-list">
              <li className="song-header" aria-hidden="true">
                <span>曲名</span>
                <span>長さ</span>
                <span>パート</span>
                <span>更新</span>
                <span />
              </li>
              {shown.map((song) => {
                const isCurrent = song.root === current;
                const openable = song.status !== "newer";
                return (
                  <li key={song.root} className="song-row">
                    <button
                      className="song-open"
                      disabled={!openable || busy}
                      title={
                        openable
                          ? undefined
                          : "この曲は新しいバージョンのアプリで開いてください"
                      }
                      onClick={() => onOpen(song.root)}
                    >
                      <span className="song-title" title={titleOf(song)}>
                        {titleOf(song)}
                        {isCurrent && <small>開いています</small>}
                      </span>
                      <span>
                        {song.duration_sec === null
                          ? "—"
                          : timeLabel(song.duration_sec)}
                      </span>
                      <span
                        className={song.status === "ok" ? "" : "song-problem"}
                      >
                        {partsLabel(song)}
                      </span>
                      <span>
                        {song.modified === null
                          ? "—"
                          : updatedLabel(song.modified)}
                      </span>
                    </button>
                    <div className="song-menu">
                      <button
                        aria-label={`${titleOf(song)}のメニュー`}
                        title="プレイリストに追加・削除"
                        aria-expanded={menu === song.root}
                        onClick={() =>
                          setMenu(menu === song.root ? null : song.root)
                        }
                      >
                        <MoreHorizontal size={16} />
                      </button>
                      {menu === song.root && (
                        // Plain buttons in tab order: two or three items need no
                        // arrow-key menu.
                        <div className="dropdown">
                          {song.status === "ok" &&
                            playlists.map((list) => (
                              <button
                                key={list.id}
                                disabled={list.items.some(
                                  (i) => i.root === song.root,
                                )}
                                onClick={() => {
                                  setMenu(null);
                                  onAddToPlaylist(song, list);
                                }}
                              >
                                「{list.name}」に追加
                              </button>
                            ))}
                          <button
                            disabled={isCurrent || busy}
                            onClick={() => {
                              setMenu(null);
                              onTrash(song);
                            }}
                          >
                            削除
                          </button>
                          {isCurrent && (
                            <p className="dropdown-note">
                              開いている曲は削除できません
                            </p>
                          )}
                        </div>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <div className="library-message">
              <p>
                {query.trim()
                  ? `「${query.trim()}」に一致する曲はありません。`
                  : "条件に一致する曲はありません。"}
              </p>
              <button
                className="button"
                onClick={() => {
                  setQuery("");
                  setPart("all");
                }}
              >
                {part === "all" ? "検索をクリア" : "絞り込みを解除"}
              </button>
            </div>
          )}
          <p className="library-hint">
            ここに音声ファイルをドロップしても取り込めます
          </p>
        </>
      )}
      {loading && songs && <span className="sr-only">更新しています</span>}
    </section>
  );
}
