/**
 * The app icon's figure (src-tauri/icon.svg) without its tile: a waveform running into
 * tab lines. The sidebar shows the same mark as the Dock.
 */
export function BrandMark({ size = 30 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="80 125 370 270"
      fill="currentColor"
      aria-hidden="true"
    >
      <rect x="92" y="216" width="26" height="92" rx="13" />
      <rect x="131" y="179" width="26" height="160" rx="13" />
      <rect x="172" y="137" width="26" height="239" rx="13" />
      <rect x="212" y="181" width="26" height="156" rx="13" />
      <rect x="250" y="216" width="26" height="94" rx="13" />
      <rect x="266" y="220" width="169" height="14" rx="7" />
      <rect x="266" y="258" width="169" height="14" rx="7" />
      <rect x="266" y="296" width="169" height="14" rx="7" />
      <circle cx="352" cy="265" r="18" />
    </svg>
  );
}
