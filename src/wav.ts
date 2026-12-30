/** Float imports/mixer channels, plus 16-bit PCM channels from older caches. */
export interface WavInfo {
  format: "pcm16" | "float32";
  channels: number;
  sampleRate: number;
  dataOffset: number;
  frames: number;
}

const PCM = 1;
const FLOAT = 3;
const EXTENSIBLE = 0xfffe;
const INVALID_FORMAT = "WAVの形式情報が不正です";
const INVALID_DATA = "WAVの音声データが不正です";
// The shared tail of KSDATAFORMAT_SUBTYPE_PCM / IEEE_FLOAT GUIDs.
const SUBFORMAT_TAIL = [0, 0, 0x10, 0, 0x80, 0, 0, 0xaa, 0, 0x38, 0x9b, 0x71];

/** Reads the header from the file's first bytes; the data chunk must start within them. */
export function parseWav(bytes: ArrayBuffer): WavInfo {
  const view = new DataView(bytes);
  const tag = (at: number) =>
    String.fromCharCode(...new Uint8Array(bytes, at, 4));
  if (bytes.byteLength < 12 || tag(0) !== "RIFF" || tag(8) !== "WAVE")
    throw new Error("WAV形式ではない音声です");
  let at = 12;
  let fmt: Omit<WavInfo, "dataOffset" | "frames"> | null = null;
  let blockAlign = 0;
  while (at + 8 <= bytes.byteLength) {
    const id = tag(at);
    const size = view.getUint32(at + 4, true);
    if (id === "fmt ") {
      if (size < 16 || at + 8 + size > bytes.byteLength)
        throw new Error(INVALID_FORMAT);
      let code = view.getUint16(at + 8, true);
      if (code === EXTENSIBLE) {
        if (size < 40) throw new Error(INVALID_FORMAT);
        const extension = view.getUint16(at + 24, true);
        if (extension < 22 || extension + 18 > size)
          throw new Error(INVALID_FORMAT);
        if (
          !SUBFORMAT_TAIL.every(
            (byte, i) => view.getUint8(at + 36 + i) === byte,
          )
        )
          throw new Error("対応していないWAVの形式です");
        code = view.getUint32(at + 32, true);
      }
      const bits = view.getUint16(at + 22, true);
      blockAlign = view.getUint16(at + 20, true);
      const format =
        code === PCM && bits === 16
          ? "pcm16"
          : code === FLOAT && bits === 32
            ? "float32"
            : null;
      if (!format) throw new Error("対応していないWAVの形式です");
      const channels = view.getUint16(at + 10, true);
      const sampleRate = view.getUint32(at + 12, true);
      if (!channels || !sampleRate || blockAlign !== channels * (bits / 8))
        throw new Error(INVALID_FORMAT);
      fmt = {
        format,
        channels,
        sampleRate,
      };
    } else if (id === "data") {
      if (!fmt) throw new Error("WAVの形式情報がありません");
      if (!size || size % blockAlign !== 0) throw new Error(INVALID_DATA);
      return {
        ...fmt,
        dataOffset: at + 8,
        frames: size / blockAlign,
      };
    }
    at += 8 + size + (size % 2);
  }
  throw new Error("WAVの音声データが見つかりません");
}

/** Interleaved samples to a left and right channel; mono is heard on both. */
export function decodeFrames(
  bytes: ArrayBuffer,
  info: WavInfo,
): [Float32Array, Float32Array] {
  const align = info.channels * (info.format === "pcm16" ? 2 : 4);
  if (!align || bytes.byteLength % align !== 0) throw new Error(INVALID_DATA);
  const frames = bytes.byteLength / align;
  const left = new Float32Array(frames);
  const right = new Float32Array(frames);
  const samples =
    info.format === "pcm16"
      ? new Int16Array(bytes, 0, frames * info.channels)
      : new Float32Array(bytes, 0, frames * info.channels);
  const scale = info.format === "pcm16" ? 1 / 32768 : 1;
  const second = info.channels > 1 ? 1 : 0;
  for (let i = 0; i < frames; i++) {
    const l = samples[i * info.channels] * scale;
    const r = samples[i * info.channels + second] * scale;
    if (!Number.isFinite(l) || !Number.isFinite(r))
      throw new Error(INVALID_DATA);
    left[i] = l;
    right[i] = r;
  }
  return [left, right];
}
