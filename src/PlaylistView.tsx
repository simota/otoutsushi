import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import {
  ChevronDown,
  ChevronUp,
  FolderOutput,
  MessageSquarePlus,
  Pencil,
  Play,
  Printer,
  Trash2,
  X,
} from "lucide-react";
import { timeLabel } from "./types";
import { composing } from "./ime";
import { NOTE_LIMIT, practiceSummary, type Playlist } from "./playlists";
import type { Song } from "./Library";
import { setlistFont, type SetlistStyle } from "./setlistStyle";

/**
 * The playlist's songs as the library knows them now (current title and length), and
 * the total length of those that can play.
 */
export function playlistRows(list: Playlist, songs: Map<string, Song> | null) {
  // As playback judges it: a song not checked yet counts as present.
  const found = (root: string) => (songs?.get(root)?.status ?? "ok") === "ok";
  const rows = list.items.map((item) => {
    const song = songs?.get(item.root);
    return {
      root: item.root,
      title: song?.title ?? item.title,
      duration: song?.duration_sec ?? item.duration_sec,
      missing: !found(item.root),
      practice: item.practice && practiceSummary(item.practice),
      note: item.note,
    };
  });
  const total = rows.reduce((n, r) => n + (r.missing ? 0 : r.duration), 0);
  return { rows, total };
}

// The printed setlist fills one A4 page, its own 10 mm margins inside it so that white
// on black reaches the paper's edges (297 mm less a millimetre against rounding): its type as large as fits, readable from the floor, the
// rest of the height shared between the rows. A set too long for one page at the
// smallest size runs onto a second.
const SHEET_HEIGHT = (296 / 25.4) * 96;
const LARGEST = 96;
const SMALLEST = 12;

/**
 * The playlist as a setlist on paper: its name, then each song numbered in playing
 * order with its length and the note after it (MC…), and the total. A song the library
 * cannot find is still listed where it was planned, marked, since the band may play it
 * anyway.
 */
export function SetlistSheet({
  list,
  songs,
  style,
}: {
  list: Playlist;
  songs: Map<string, Song> | null;
  style: SetlistStyle;
}) {
  const font = setlistFont(style.font);
  const { rows, total } = playlistRows(list, songs);
  const sheet = useRef<HTMLDivElement>(null);
  const text = JSON.stringify([list.name, rows, font.id]);
  // Laid out at the page's width (styles.css), so its height here is its height on
  // paper: the largest type that fits, found before the preview is painted. The sheet
  // is at least a page tall, so it fits while it is no taller. A title split over lines
  // reads badly from the floor, so the type stays small enough to keep each on one line,
  // unless a title is too long for one even at the smallest size.
  useLayoutEffect(() => {
    const el = sheet.current!;
    const titles = [
      ...el.querySelectorAll<HTMLElement>(".setlist-sheet-title"),
    ];
    const apply = (size: number) =>
      el.style.setProperty("--setlist-size", `${size}px`);
    const fitsPage = (size: number) => {
      apply(size);
      return el.getBoundingClientRect().height <= SHEET_HEIGHT + 0.5;
    };
    // The title is a line of 1.2em (styles.css): taller is more than one line.
    const fitsLines = (size: number) =>
      fitsPage(size) &&
      titles.every((t) => t.getBoundingClientRect().height < size * 1.2 * 1.5);
    const largest = (fits: (size: number) => boolean) => {
      let low = SMALLEST;
      let high = LARGEST;
      while (low < high) {
        const middle = Math.ceil((low + high) / 2);
        if (fits(middle)) low = middle;
        else high = middle - 1;
      }
      return low;
    };
    apply(fitsLines(SMALLEST) ? largest(fitsLines) : largest(fitsPage));
  }, [text]);
  return (
    <div
      className={`setlist-sheet ${style.inverted ? "inverted" : ""}`}
      ref={sheet}
      style={
        {
          "--setlist-font": font.family,
          "--setlist-weight": font.weight,
        } as CSSProperties
      }
    >
      {/* The sheet is the whole page: no margin of the paper's own around it. */}
      <style>{"@page { size: A4; margin: 0; }"}</style>
      <h1>{list.name}</h1>
      <ol>
        {rows.map((row) => [
          <li key={row.root}>
            <span className="setlist-sheet-title">{row.title}</span>
            <span className="setlist-sheet-time">
              {row.missing ? "見つかりません" : timeLabel(row.duration)}
            </span>
          </li>,
          row.note && (
            <li key={`${row.root}-note`} className="setlist-sheet-note">
              {row.note}
            </li>
          ),
        ])}
      </ol>
      <p className="setlist-sheet-total">
        {rows.length}曲 · 合計 {timeLabel(total)}
      </p>
    </div>
  );
}

/**
 * The note after a song (MC, a costume change…): shown between it and the next song,
 * edited in place. Saving an empty note removes it.
 */
function StageNote({
  title,
  note,
  editing,
  onEdit,
  onSave,
  onClose,
}: {
  title: string;
  note: string | undefined;
  editing: boolean;
  onEdit: () => void;
  onSave: (note: string) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState(note ?? "");
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (editing) {
      setText(note ?? "");
      field.current?.focus();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editing]);
  function save() {
    onSave(text);
    onClose();
  }
  if (editing)
    return (
      <li className="playlist-note editing">
        <input
          ref={field}
          aria-label={`${title}の後の注釈`}
          placeholder="例：MC（メンバー紹介）"
          maxLength={NOTE_LIMIT}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            // IME confirmation/cancellation is not a note shortcut.
            if (composing(e)) return;
            if (e.key === "Enter") save();
            if (e.key === "Escape") onClose();
          }}
        />
        <button className="button" onClick={save}>
          保存
        </button>
        <button className="button" onClick={onClose}>
          キャンセル
        </button>
      </li>
    );
  if (!note) return null;
  return (
    <li className="playlist-note">
      <span>{note}</span>
      <button
        aria-label={`${title}の後の注釈を編集`}
        title="注釈を編集"
        onClick={onEdit}
      >
        <Pencil size={13} />
      </button>
      <button
        aria-label={`${title}の後の注釈を削除`}
        title="注釈を削除"
        onClick={() => onSave("")}
      >
        <X size={13} />
      </button>
    </li>
  );
}

export function PlaylistView({
  list,
  songs,
  playing,
  busy,
  focusName,
  onPlay,
  onOpen,
  onRename,
  onMove,
  onRemove,
  onNote,
  onDelete,
  onExport,
  onPrint,
  onNormalize,
  onLibrary,
}: {
  list: Playlist;
  /** The library's current view of each song, by folder; missing ones are absent. */
  songs: Map<string, Song> | null;
  playing: boolean;
  busy: boolean;
  focusName: boolean;
  onPlay: () => void;
  onOpen: (root: string) => void;
  onRename: (name: string) => void;
  onMove: (index: number, direction: -1 | 1) => void;
  onRemove: (root: string) => void;
  /** Sets the note after a song; an empty one removes it. */
  onNote: (root: string, note: string) => void;
  onDelete: () => void;
  /** Writes the playlist with its songs into a folder. */
  onExport: () => void;
  /** Opens the setlist's print preview. */
  onPrint: () => void;
  /** Turns 音量を揃える on or off. */
  onNormalize: (on: boolean) => void;
  onLibrary: () => void;
}) {
  const [editing, setEditing] = useState(focusName);
  const [name, setName] = useState(list.name);
  const field = useRef<HTMLInputElement>(null);
  // The song whose note is being written.
  const [noting, setNoting] = useState<string | null>(null);
  // Another playlist, or a new one to name, starts the heading afresh.
  useEffect(() => {
    setEditing(focusName);
    setName(list.name);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list.id, focusName]);
  useEffect(() => {
    if (editing) field.current?.select();
  }, [editing]);

  const { rows, total } = playlistRows(list, songs);
  const playable = rows.some((r) => !r.missing);

  function save() {
    const value = name.trim();
    if (!value) return;
    onRename(value);
    setEditing(false);
  }

  return (
    <section
      className="playlist-view"
      aria-label={`プレイリスト「${list.name}」`}
    >
      <div className="library-heading">
        {editing ? (
          <div className="playlist-rename">
            <input
              ref={field}
              aria-label="プレイリスト名"
              maxLength={80}
              value={name}
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => {
                // IME confirmation/cancellation is not a playlist shortcut.
                if (composing(e)) return;
                if (e.key === "Enter") save();
                if (e.key === "Escape") {
                  setName(list.name);
                  setEditing(false);
                }
              }}
            />
            <button className="button" disabled={!name.trim()} onClick={save}>
              保存
            </button>
          </div>
        ) : (
          <>
            <h1>{list.name}</h1>
            <button className="text-button" onClick={() => setEditing(true)}>
              名前を変更
            </button>
          </>
        )}
        <span className="heading-gap" />
        <label
          className="check"
          title="各曲の大きさを測り、同じくらいの音量で再生します。曲ごとの音量はそのまま掛かります"
        >
          <input
            type="checkbox"
            checked={list.normalize === true}
            onChange={(e) => onNormalize(e.target.checked)}
          />
          音量を揃える
        </label>
        <button
          className="button"
          title="曲のデータごとフォルダに書き出します。別のMacやiPhone版で読み込めます"
          disabled={!playable || busy}
          onClick={onExport}
        >
          <FolderOutput size={14} />
          書き出す
        </button>
        <button
          className="button"
          title="セットリストとしてA4の紙に印刷します。PDFにも保存できます"
          disabled={!list.items.length}
          onClick={onPrint}
        >
          <Printer size={14} />
          印刷
        </button>
        <button className="button" onClick={onDelete}>
          <Trash2 size={14} />
          削除
        </button>
        <button
          className="button primary"
          aria-label="プレイリストを再生"
          disabled={!playable || busy}
          onClick={onPlay}
        >
          <Play size={15} />
          再生
        </button>
      </div>
      <p className="library-count">
        {list.items.length}曲 · {timeLabel(total)}
        {playing && (
          <span className="now-playing-tag">再生中のプレイリスト</span>
        )}
      </p>
      {list.items.length ? (
        <ol className="song-list playlist-songs">
          {rows.map((row, index) => [
            <li
              key={row.root}
              className={`song-row ${row.missing ? "missing" : ""}`}
            >
              <span className="playlist-index">{index + 1}</span>
              <button
                className="song-open"
                disabled={row.missing || busy}
                onClick={() => onOpen(row.root)}
              >
                <span className="song-title" title={row.title}>
                  {row.title}
                  {row.missing && <small>見つかりません</small>}
                  {row.practice && (
                    <small className="practice-summary">{row.practice}</small>
                  )}
                </span>
                <span>{row.missing ? "—" : timeLabel(row.duration)}</span>
              </button>
              <div className="playlist-item-actions">
                <button
                  aria-label={`${row.title}を上へ移動`}
                  title="上へ移動"
                  disabled={index === 0}
                  onClick={() => onMove(index, -1)}
                >
                  <ChevronUp size={14} />
                </button>
                <button
                  aria-label={`${row.title}を下へ移動`}
                  title="下へ移動"
                  disabled={index === list.items.length - 1}
                  onClick={() => onMove(index, 1)}
                >
                  <ChevronDown size={14} />
                </button>
                <button
                  aria-label={`${row.title}の後に注釈を追加`}
                  title="この曲の後に注釈（MCなど）を追加"
                  onClick={() => setNoting(row.root)}
                >
                  <MessageSquarePlus size={14} />
                </button>
                <button
                  aria-label={`${row.title}をプレイリストから外す`}
                  title="プレイリストから外す"
                  onClick={() => onRemove(row.root)}
                >
                  <X size={14} />
                </button>
              </div>
            </li>,
            <StageNote
              key={`${row.root}-note`}
              title={row.title}
              note={row.note}
              editing={noting === row.root}
              onEdit={() => setNoting(row.root)}
              onSave={(note) => onNote(row.root, note)}
              onClose={() => setNoting(null)}
            />,
          ])}
        </ol>
      ) : (
        <div className="library-empty">
          <h2>まだ曲がありません</h2>
          <p>ライブラリの曲のメニューから追加できます。</p>
          <button className="button" onClick={onLibrary}>
            ライブラリへ
          </button>
        </div>
      )}
    </section>
  );
}
