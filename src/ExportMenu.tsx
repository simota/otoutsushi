import type { ReactNode, RefObject } from "react";
import { ArrowDownToLine, ChevronDown } from "lucide-react";
import { fretted, type Track } from "./types";

/** Files the 書き出し menu writes from the score: extension, name and file name suffix. */
export const EXPORTS = {
  musicxml: { extension: "musicxml", label: "MusicXML", suffix: "" },
  midi: { extension: "mid", label: "MIDI", suffix: "" },
  chords: { extension: "txt", label: "コード譜・歌詞", suffix: " - コード譜" },
  tab: { extension: "txt", label: "TAB譜", suffix: " - TAB" },
  lrc: { extension: "lrc", label: "歌詞", suffix: "" },
  chordpro: { extension: "cho", label: "ChordPro", suffix: "" },
  gp: { extension: "gp", label: "Guitar Pro", suffix: "" },
} as const;
export type ExportFormat = keyof typeof EXPORTS;
/** "span" is the mix of the selected loop range only, e.g. a passage to practise. */
export type AudioExport = "stems" | "mix" | "span";

/**
 * The song's 書き出し menu: score and text files, audio, and the print preview. Each
 * item that cannot be used says why.
 */
export function ExportMenu({
  summaryRef,
  transcribed,
  busy,
  track,
  hasLyrics,
  hasStems,
  mixReady,
  hasSpan,
  onFile,
  onAudio,
  onPrint,
}: {
  /** Focus returns here when the print preview closes. */
  summaryRef: RefObject<HTMLElement | null>;
  /** Whether the song has parts; before that there is nothing to export. */
  transcribed: boolean;
  busy: boolean;
  /** The part shown, written by the TAB export. */
  track: Track | undefined;
  hasLyrics: boolean;
  /** Whether the separated parts and the rest of the recording are loaded. */
  hasStems: boolean;
  mixReady: boolean;
  /** Whether a span shorter than the song is selected. */
  hasSpan: boolean;
  onFile: (format: ExportFormat) => void;
  onAudio: (kind: AudioExport) => void;
  onPrint: () => void;
}) {
  return (
    <details className="export-menu">
      <summary ref={summaryRef} className="button">
        <ArrowDownToLine size={15} />
        書き出し
        <ChevronDown size={13} />
      </summary>
      {!transcribed && (
        // Opening it says why there is nothing to export yet.
        <div className="dropdown">
          <p className="dropdown-note">解析すると書き出せます</p>
        </div>
      )}
      {transcribed && (
        <div
          className="dropdown export-dropdown"
          // A chosen item closes the menu instead of leaving it over the page.
          onClick={(e) => {
            if ((e.target as Element).closest("button"))
              e.currentTarget.parentElement?.removeAttribute("open");
          }}
        >
          {/* A file is written by a job of its own; one runs at a time. */}
          <p className="dropdown-group" id="export-score">
            楽譜（他のアプリで開く）
          </p>
          <div role="group" aria-labelledby="export-score">
            <Item busy={busy} onClick={() => onFile("musicxml")}>
              MusicXML (.musicxml)
            </Item>
            <Item busy={busy} onClick={() => onFile("midi")}>
              MIDI (.mid)
            </Item>
            <Item
              busy={busy}
              title="TAB・五線譜・奏法・コードの押さえ方・曲の構成を、Guitar Pro 7以降の形式で書き出します（Guitar Pro・MuseScore・TuxGuitarなどで開けます）"
              onClick={() => onFile("gp")}
            >
              Guitar Pro (.gp)
            </Item>
          </div>
          <p className="dropdown-group" id="export-text">
            テキスト
          </p>
          <div role="group" aria-labelledby="export-text">
            <Item busy={busy} onClick={() => onFile("chords")}>
              コード譜・歌詞 (.txt)
            </Item>
            <Item
              busy={busy}
              title="コード・歌詞・構成を、歌本アプリで読めるChordPro形式で書き出します"
              onClick={() => onFile("chordpro")}
            >
              ChordPro (.cho)
            </Item>
            <Item
              busy={busy}
              id="export-tab"
              reason={
                !track ||
                !(fretted(track.instrument) || track.instrument === "drums")
                  ? "ギター・ベース・ドラムのパートを選ぶと書き出せます"
                  : undefined
              }
              title={
                track && fretted(track.instrument)
                  ? `${track.name}のTABをテキストで書き出します`
                  : track?.instrument === "drums"
                    ? `${track.name}をテキストのドラム譜で書き出します`
                    : undefined
              }
              onClick={() => onFile("tab")}
            >
              {track?.instrument === "drums"
                ? "ドラム譜 (.txt)"
                : "TAB譜 (.txt)"}
            </Item>
            <Item
              busy={busy}
              id="export-lrc"
              reason={
                hasLyrics
                  ? undefined
                  : "プレイヤーで歌詞を認識すると書き出せます"
              }
              title="時刻付きの歌詞を書き出します"
              onClick={() => onFile("lrc")}
            >
              歌詞 (.lrc)
            </Item>
          </div>
          <p className="dropdown-group" id="export-audio">
            音声
          </p>
          <div role="group" aria-labelledby="export-audio">
            <Item
              busy={busy}
              id="export-stems"
              reason={
                hasStems
                  ? undefined
                  : "パートを分離して採譜した曲で書き出せます"
              }
              title="分離したパートと残りの音を、それぞれWAVで書き出します"
              onClick={() => onAudio("stems")}
            >
              分離音 (WAV)
            </Item>
            <Item
              busy={busy}
              id="export-mix"
              reason={mixReady ? undefined : "音源を読み込むと書き出せます"}
              title="曲全体を、現在の音量・キー・速度で書き出します"
              onClick={() => onAudio("mix")}
            >
              現在のミックス (WAV)
            </Item>
            <Item
              busy={busy}
              id="export-span"
              reason={
                !mixReady
                  ? "音源を読み込むと書き出せます"
                  : hasSpan
                    ? undefined
                    : "波形をドラッグして範囲を選択すると書き出せます"
              }
              title="選択範囲だけを、現在の音量・キー・速度で書き出します"
              onClick={() => onAudio("span")}
            >
              選択範囲のミックス (WAV)
            </Item>
          </div>
          <hr className="dropdown-rule" />
          <button onClick={onPrint}>PDF・印刷</button>
        </div>
      )}
    </details>
  );
}

/**
 * One file of the menu. An item that cannot be used yet says why below its name, in
 * view and as its description: a disabled button shows no tooltip to the keyboard,
 * and in some browsers none to the pointer either. Its name stays the format alone.
 */
function Item({
  id,
  busy,
  reason,
  title,
  onClick,
  children,
}: {
  id?: string;
  busy: boolean;
  /** Why the item cannot be used; undefined when it can. */
  reason?: string;
  title?: string;
  onClick: () => void;
  children: ReactNode;
}) {
  const describedBy = reason && id ? `${id}-reason` : undefined;
  return (
    <>
      <button
        disabled={busy || !!reason}
        title={reason ?? title}
        aria-describedby={describedBy}
        onClick={onClick}
      >
        {children}
      </button>
      {reason && (
        <p className="dropdown-reason" id={describedBy}>
          {reason}
        </p>
      )}
    </>
  );
}
