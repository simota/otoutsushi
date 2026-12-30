import { useEffect, useState } from "react";
import { ArrowDownToLine, RotateCw, Trash2 } from "lucide-react";

export type ModelName = "separation" | "lyrics" | "harmony" | "roformer" | "guitar";

export interface ModelStatus {
  pitch: boolean;
  separation: boolean;
  lyrics: boolean;
  harmony: boolean;
  roformer: boolean;
  guitar: boolean;
  models?: Record<ModelName, { size: number; bundled: boolean }>;
}

export interface Storage {
  total: number;
  songs: number;
  practice: number;
  trash: number;
  trash_songs: number;
}

// Download sizes of the pinned files (README, THIRD_PARTY_NOTICES), shown before one exists.
export const MODELS: {
  name: ModelName;
  label: string;
  file: string;
  use: string;
  size: number;
  note?: string;
}[] = [
  {
    name: "guitar",
    label: "ギター採譜",
    file: "GAPS",
    use: "準備すると、ギター専用モデルで音符の開始と終了を解析します",
    size: 99_256_753,
  },
  {
    name: "separation",
    label: "音源分離",
    file: "htdemucs_6s",
    use: "バンド音源をパートに分けます",
    size: 54_996_327,
  },
  {
    name: "roformer",
    label: "高精度の音源分離",
    file: "BS-RoFormer SW",
    use: "準備すると、バンド音源をより正確にパートに分けます。3分の曲で約8分かかります",
    size: 699_412_152,
    note: "ライセンス未確認のため個人利用に限ります",
  },
  {
    name: "lyrics",
    label: "歌詞認識",
    file: "Whisper small",
    use: "歌詞を認識します",
    size: 483_617_219,
  },
  {
    name: "harmony",
    label: "コーラス分離",
    file: "UVR karaoke",
    use: "ボーカルをメインとコーラスに分けます",
    size: 52_786_726,
    note: "ライセンス未確認のため個人利用に限ります",
  },
];

export function sizeLabel(bytes: number) {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(2)}GB`;
  if (bytes >= 1e6) return `${Math.round(bytes / 1e6)}MB`;
  if (bytes >= 1e3) return `${Math.round(bytes / 1e3)}KB`;
  return `${bytes}B`;
}

export function Settings({
  status,
  storage,
  storageLoading,
  storageError,
  folder,
  busy,
  onPrepare,
  onRemove,
  onClearPractice,
  onEmptyTrash,
  onReload,
}: {
  status: ModelStatus;
  storage: Storage | null;
  storageLoading: boolean;
  storageError: boolean;
  folder: string;
  busy: boolean;
  onPrepare: (name: ModelName) => void;
  onRemove: (name: ModelName, label: string, size: number) => void;
  onClearPractice: () => void;
  onEmptyTrash: () => void;
  onReload: () => void;
}) {
  // A short count shows nothing; only a slower one says it is counting.
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (!storageLoading) return setSlow(false);
    const timer = setTimeout(() => setSlow(true), 150);
    return () => clearTimeout(timer);
  }, [storageLoading]);
  const counting = slow ? "計算中…" : "";

  return (
    <section className="settings" aria-label="設定">
      <div className="library-heading">
        <h1>設定</h1>
      </div>

      <h2>モデル</h2>
      <ul className="settings-list">
        {MODELS.map((model) => {
          const info = status.models?.[model.name];
          const ready = status[model.name];
          const bundled = info?.bundled ?? false;
          const downloaded = (info?.size ?? 0) > 0;
          return (
            <li key={model.name}>
              <div className="settings-main">
                <strong>{model.label}</strong>
                <small>
                  {model.file} · {model.use}
                </small>
                {model.note && (
                  <small className="warning-text">{model.note}</small>
                )}
              </div>
              <span className="settings-size">
                {sizeLabel(downloaded ? info!.size : model.size)}
              </span>
              <span className="settings-state">
                {bundled ? "アプリに同梱" : ready ? "準備済み" : "未準備"}
              </span>
              {downloaded ? (
                <button
                  className="button"
                  disabled={busy}
                  onClick={() => onRemove(model.name, model.label, info!.size)}
                >
                  <Trash2 size={14} />
                  削除
                </button>
              ) : bundled ? (
                <span className="settings-action">—</span>
              ) : (
                <button
                  className="button"
                  disabled={busy}
                  onClick={() => onPrepare(model.name)}
                >
                  <ArrowDownToLine size={14} />
                  準備
                </button>
              )}
            </li>
          );
        })}
      </ul>

      <h2>保存先</h2>
      {storageError ? (
        <div className="library-message">
          <p>保存先の容量を確認できません。</p>
          <button className="button" onClick={onReload}>
            <RotateCw size={14} />
            再読み込み
          </button>
        </div>
      ) : (
        <ul className="settings-list">
          <li>
            <div className="settings-main">
              <strong>曲の保存先</strong>
              <small className="settings-path">{folder}</small>
            </div>
            <span className="settings-size">
              {storage ? sizeLabel(storage.total) : counting}
            </span>
            <span className="settings-state">
              {storage ? `${storage.songs}曲` : ""}
            </span>
            <span className="settings-action" />
          </li>
          <li>
            <div className="settings-main">
              <strong>ミキサー用の音源</strong>
              <small>
                必要なときに作り直します。開いている曲の分は残します
              </small>
            </div>
            <span className="settings-size">
              {storage ? sizeLabel(storage.practice) : counting}
            </span>
            <span className="settings-state" />
            <button
              className="button"
              disabled={busy || !storage?.practice}
              onClick={onClearPractice}
            >
              <Trash2 size={14} />
              削除
            </button>
          </li>
          <li>
            <div className="settings-main">
              <strong>ごみ箱</strong>
              <small>ライブラリで削除した曲</small>
            </div>
            <span className="settings-size">
              {storage ? sizeLabel(storage.trash) : counting}
            </span>
            <span className="settings-state">
              {storage
                ? storage.trash_songs
                  ? `${storage.trash_songs}曲`
                  : "ごみ箱は空です"
                : ""}
            </span>
            {storage?.trash_songs ? (
              <button
                className="button danger"
                disabled={busy}
                onClick={onEmptyTrash}
              >
                空にする
              </button>
            ) : (
              <span className="settings-action" />
            )}
          </li>
        </ul>
      )}

      <h2>このアプリについて</h2>
      <p className="settings-about">
        <span className="local-dot" />
        音声はこの端末で処理し、送信しません。モデルの準備にだけ通信を使います。
        <br />
        Otoutsushi バージョン {__APP_VERSION__}
      </p>
    </section>
  );
}
