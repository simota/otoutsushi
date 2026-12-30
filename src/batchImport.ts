/**
 * Importing several recordings in one go: each is imported, and transcribed when the
 * separation model is ready, one after another. A file that fails does not stop the
 * others; 中止 stops the one in progress and those still waiting.
 */

/** How one file of a batch ended. */
export type BatchResult =
  | { path: string; status: "transcribed" | "imported" }
  | { path: string; status: "failed"; reason: string }
  | { path: string; status: "transcribe-failed"; reason: string };

/** The file's name without its folder and extension, as the imported song is titled. */
export function fileLabel(path: string) {
  const name = path.split(/[\\/]/).pop() ?? path;
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(0, dot) : name;
}

/** The progress line of the file at `index` (from 0) of `count`, e.g. "2/5曲目「Song」：…". */
export function batchProgress(
  index: number,
  count: number,
  path: string,
  message: string | undefined,
) {
  return `${index + 1}/${count}曲目「${fileLabel(path)}」：${message ?? "処理しています…"}`;
}

/**
 * What a finished or stopped batch did: songs added, how many were transcribed, and
 * each file that failed with its reason. `total` counts the files chosen, so files not
 * reached after 中止 are reported too.
 */
export function batchSummary(
  results: BatchResult[],
  total: number,
  stopped: boolean,
) {
  const added = results.filter((r) => r.status !== "failed").length;
  const transcribed = results.filter((r) => r.status === "transcribed").length;
  const parts = [
    stopped
      ? `中止しました。${total}曲中${added}曲を取り込みました`
      : `${total}曲中${added}曲を取り込みました`,
  ];
  if (transcribed) parts.push(`${transcribed}曲は採譜済み`);
  const untranscribed = results.filter((r) => r.status === "imported").length;
  if (untranscribed) parts.push(`${untranscribed}曲は未解析`);
  const waiting = total - results.length;
  if (waiting > 0) parts.push(`残りの${waiting}曲は取り込んでいません`);
  const failures = results
    .filter(
      (r): r is Extract<BatchResult, { reason: string }> =>
        r.status === "failed" || r.status === "transcribe-failed",
    )
    .map((r) =>
      r.status === "failed"
        ? `「${fileLabel(r.path)}」を取り込めません：${r.reason}`
        : `「${fileLabel(r.path)}」は取り込みましたが採譜できません：${r.reason}`,
    );
  return { text: parts.join("・"), failures };
}
