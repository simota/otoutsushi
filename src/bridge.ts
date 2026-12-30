import { convertFileSrc, invoke, isTauri } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { open, save, confirm } from "@tauri-apps/plugin-dialog";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import type { Progress } from "./types";
import { readPreference } from "./preferences";

export const native = isTauri();
export interface Confirmation {
  message: string;
  /** The button that goes ahead, e.g. "削除" or "破棄". */
  confirm: string;
}
type Asker = (question: Confirmation) => Promise<boolean>;
let asker: Asker | null = null;
let asking = false;

/**
 * Routes confirmations to the app's own dialog, which focuses Cancel. The system
 * dialog makes its first, confirming button the default, so Return would go ahead.
 */
export function setConfirmation(handler: Asker | null) {
  asker = handler;
}
async function ask(question: Confirmation) {
  // A second action must not replace the dialog and strand the first caller,
  // or reuse its answer to authorize a different destructive operation.
  if (asking) return false;
  asking = true;
  try {
    if (asker) return await asker(question);
    return native
      ? await confirm(question.message, {
          title: "Otoutsushi",
          kind: "warning",
          okLabel: question.confirm,
          cancelLabel: "キャンセル",
        })
      : window.confirm(question.message);
  } finally {
    asking = false;
  }
}
export async function confirmDiscard() {
  return ask({ message: "未保存の変更を破棄しますか？", confirm: "破棄" });
}
export async function confirmPlaylistDelete(name: string) {
  return ask({
    message: `プレイリスト「${name}」を削除しますか？曲そのものは削除されません。`,
    confirm: "削除",
  });
}
export async function guardClose(dirty: boolean) {
  if (!native) return () => {};
  return getCurrentWindow().onCloseRequested(async (event) => {
    if (dirty) {
      event.preventDefault();
      if (await confirmDiscard()) await getCurrentWindow().destroy();
    }
  });
}
export async function printScore() {
  if (native) await invoke("print_score");
  else window.print();
}
// Jobs stopped by the user. An action can run several operations under one job, and
// the worker knows a job only while one of them runs: a stop between them, e.g. during
// the save before an analysis, must still keep the next one from starting.
const cancelled = new Set<string>();
function stopIfCancelled(id: string) {
  if (cancelled.has(id)) throw new Error("処理を中止しました");
}
export async function rpc<T>(
  request: Record<string, unknown>,
  onProgress?: (value: Progress) => void,
  id: string = crypto.randomUUID(),
): Promise<T> {
  stopIfCancelled(id);
  if (native) {
    const off = await listen<Progress>("worker", (event) => {
      if (event.payload.id === id && event.payload.event === "progress")
        onProgress?.(event.payload);
    });
    try {
      stopIfCancelled(id);
      return await invoke<T>("rpc", { id, request });
    } finally {
      off();
    }
  }
  const response = await fetch("/api/rpc", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, request }),
  });
  if (!response.ok || !response.body)
    throw new Error("解析エンジンに接続できません");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let result: T | undefined;
  const receive = (line: string) => {
    if (!line.trim()) return;
    const event = JSON.parse(line);
    if (event.event === "error") throw new Error(event.message);
    if (event.event === "result") result = event.data as T;
    // Heartbeats only show the worker is alive; they must not clear the progress.
    else if (event.event === "progress") onProgress?.(event);
  };
  try {
    for (;;) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      let index;
      while ((index = buffer.indexOf("\n")) >= 0) {
        receive(buffer.slice(0, index));
        buffer = buffer.slice(index + 1);
      }
      if (done) {
        receive(buffer);
        break;
      }
    }
    if (result === undefined)
      throw new Error("処理を中止しました、またはエンジンが終了しました");
    return result;
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
/**
 * Runs a job that saves the song as it ends. A stop that lands after that save, before
 * the result arrives, would leave the editor a revision behind the saved song and its
 * next save refused; the song as the job saved it is returned instead.
 */
export async function savingJob<T extends { project: { revision: number } }>(
  request: Record<string, unknown> & { root: string },
  revision: number,
  onProgress: (value: Progress) => void,
  id: string,
): Promise<T> {
  try {
    return await rpc<T>(request, onProgress, id);
  } catch (error) {
    if (!cancelled.has(id)) throw error;
    let saved: T;
    try {
      saved = await rpc<T>({ command: "load", root: request.root });
    } catch {
      throw error;
    }
    if (saved.project.revision === revision) throw error;
    return saved;
  }
}
export async function cancel(id: string) {
  if (id) cancelled.add(id);
  if (native) return invoke("cancel", { id });
  await fetch("/api/cancel", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id }),
  });
}
/**
 * The recordings chosen to import, in the order chosen; empty when cancelled. The
 * development browser asks for one path, or several as a JSON array of paths.
 */
export async function chooseAudio(): Promise<string[]> {
  if (native) {
    const chosen = await open({
      multiple: true,
      filters: [{ name: "Audio", extensions: ["wav", "mp3", "flac", "m4a"] }],
    });
    return chosen ?? [];
  }
  return audioPaths(window.prompt("音声ファイルの絶対パス"));
}
/** The paths typed into the development prompt: one path, or a JSON array of them. */
export function audioPaths(answer: string | null): string[] {
  const text = answer?.trim() ?? "";
  if (!text) return [];
  if (text.startsWith("[")) {
    try {
      const list: unknown = JSON.parse(text);
      if (Array.isArray(list))
        return list.filter(
          (item): item is string => typeof item === "string" && item !== "",
        );
    } catch {
      // Not a list after all: a path that starts with "[".
    }
  }
  return [text];
}
export async function chooseProject() {
  // The remembered folder is optional when browser storage is unavailable.
  const defaultPath = readPreference("lastProject") ?? undefined;
  return native
    ? await open({
        directory: true,
        multiple: false,
        defaultPath,
      })
    : window.prompt("曲のフォルダの絶対パス");
}
/** Where new songs are saved, and where the library looks for them. */
export async function projectsFolder() {
  return native ? await invoke<string>("projects_folder") : ".runtime/projects";
}
export async function confirmTrash(title: string) {
  return ask({
    message: `「${title}」を削除しますか？ 譜面・分離音・歌詞を含む曲のフォルダをごみ箱フォルダへ移します。`,
    confirm: "削除",
  });
}
/** A yes/no question before something that removes data. */
export async function confirmAction(message: string, okLabel: string) {
  return ask({ message, confirm: okLabel });
}
export async function newRoot() {
  const name = crypto.randomUUID();
  return native
    ? await invoke<string>("default_project_root", { name })
    : `.runtime/projects/${name}`;
}
export async function chooseExport(title: string, extension: string) {
  return native
    ? await save({
        defaultPath: `${title}.${extension}`,
        filters: [{ name: extension, extensions: [extension] }],
      })
    : window.prompt("書き出し先の絶対パス", `.runtime/${title}.${extension}`);
}
export async function chooseFolder() {
  return native
    ? await open({ directory: true, multiple: false })
    : window.prompt("書き出し先フォルダの絶対パス", ".runtime");
}
/** A playlist folder written by 書き出す, on this Mac or the iPhone app. */
export async function choosePlaylistBundle() {
  return native
    ? await open({ directory: true, multiple: false })
    : window.prompt("書き出したプレイリストのフォルダの絶対パス");
}
export function audioUrl(path: string) {
  return native
    ? convertFileSrc(path)
    : `/api/audio?path=${encodeURIComponent(path)}`;
}
/**
 * Files dragged onto the window. Only the desktop app learns a dropped file's path;
 * the development browser cannot, so it reports nothing.
 */
export async function onFileDrop(handlers: {
  over: (active: boolean) => void;
  drop: (paths: string[]) => void;
}) {
  if (!native) return () => {};
  return getCurrentWebview().onDragDropEvent((event) => {
    const e = event.payload;
    if (e.type === "enter" || e.type === "over") handlers.over(true);
    else if (e.type === "leave") handlers.over(false);
    else {
      handlers.over(false);
      handlers.drop(e.paths);
    }
  });
}

/** The text to show for a failure: an Error's own message, without its "Error:" prefix. */
export function messageOf(e: unknown) {
  return e instanceof Error ? e.message : String(e);
}
