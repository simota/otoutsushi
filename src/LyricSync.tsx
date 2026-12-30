import { useState } from "react";
import { playhead } from "./playhead";
import { lyricsText, nextStamp, parseLyrics, syncedLines } from "./lyricSyncModel";
import { timeLabel, type LyricLine } from "./types";

/**
 * Lyrics typed or pasted in, then timed by ear: while the song plays, a press at the start
 * of each sung line stamps it. Works without the recognition model, and where
 * recognition mishears, so the song sheet and the LRC export can carry the real words.
 */
export function LyricSync({
  lines,
  duration,
  busy,
  onSave,
  onClose,
}: {
  lines: readonly LyricLine[];
  duration: number;
  busy: boolean;
  onSave: (lines: LyricLine[]) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState(() => lyricsText(lines));
  const [texts, setTexts] = useState<string[] | null>(null);
  const [starts, setStarts] = useState<number[]>([]);
  const [message, setMessage] = useState("");
  if (!texts) {
    const count = parseLyrics(text).length;
    return (
      <div className="lyric-sync">
        <label className="field">
          <span>歌詞（1行ずつ。空行は無視します）</span>
          <textarea
            rows={8}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
        <p className="hint">
          曲を再生しながら、各行の歌い出しで「この行を開始」を押して時刻を付けます。保存すると今の歌詞を置き換えます（元に戻すで取り消せます）。
        </p>
        <div className="lyric-sync-actions">
          <button
            className="button primary"
            disabled={!count}
            onClick={() => {
              setTexts(parseLyrics(text));
              setStarts([]);
              setMessage("");
            }}
          >
            {count}行の同期を始める
          </button>
          <button className="button" onClick={onClose}>
            キャンセル
          </button>
        </div>
      </div>
    );
  }
  const done = starts.length;
  const stamp = () => {
    const at = nextStamp(starts, playhead.get());
    if (at === null) {
      setMessage(
        `前の行（${timeLabel(starts.at(-1)!)}）より後の位置で押してください`,
      );
      return;
    }
    setMessage("");
    setStarts([...starts, at]);
  };
  return (
    <div className="lyric-sync" role="group" aria-label="歌詞の同期">
      <p className="lyric-sync-progress" aria-live="polite">
        {done} / {texts.length} 行
        {done > 0 &&
          `（直前：${timeLabel(starts[done - 1])}「${texts[done - 1]}」）`}
      </p>
      <p className="lyric-sync-next">
        {done < texts.length ? texts[done] : "すべての行に時刻を付けました"}
      </p>
      {message && <p className="hint warning-text">{message}</p>}
      <div className="lyric-sync-actions">
        <button
          className="button primary"
          // Return or a click: the key stays on this button while the song plays.
          autoFocus
          disabled={done >= texts.length}
          onClick={stamp}
        >
          この行を開始
        </button>
        <button
          className="button"
          disabled={!done}
          onClick={() => {
            setMessage("");
            setStarts(starts.slice(0, -1));
          }}
        >
          1行戻す
        </button>
        <button
          className="button"
          disabled={busy || !done}
          onClick={() => onSave(syncedLines(texts, starts, duration))}
        >
          {done < texts.length ? `${done}行を保存` : "保存"}
        </button>
        <button className="button" onClick={() => setTexts(null)}>
          歌詞の入力に戻る
        </button>
        <button className="button" onClick={onClose}>
          中止
        </button>
      </div>
      {done < texts.length && done > 0 && (
        <p className="hint">
          途中で保存すると、時刻を付けていない{texts.length - done}
          行は含めません。
        </p>
      )}
    </div>
  );
}
