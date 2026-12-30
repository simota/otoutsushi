import type { ComponentProps, ReactNode } from "react";
import type { MixerState } from "./mixer";

/** A channel's mute, solo and volume. */
function MixerStrip({
  name,
  id,
  state,
  onMute,
  onSolo,
  onVolume,
}: {
  name: string;
  id: string;
  state: MixerState;
  onMute: (id: string) => void;
  onSolo: (id: string) => void;
  onVolume: (id: string, volume: number) => void;
}) {
  const volume = state.volumes[id] ?? 1;
  return (
    <div className="part-mixer">
      <button
        // The name starts with the visible letter, so speech input can say "M".
        aria-label={`M ${name}をミュート`}
        aria-pressed={state.muted.includes(id)}
        onClick={() => onMute(id)}
      >
        M
      </button>
      <button
        aria-label={`S ${name}をソロ`}
        aria-pressed={state.solo === id}
        onClick={() => onSolo(id)}
      >
        S
      </button>
      <input
        type="range"
        aria-label={`${name}の音量`}
        aria-valuetext={`${Math.round(volume * 100)}%`}
        min={0}
        max={1}
        step={0.01}
        value={volume}
        onChange={(e) => onVolume(id, Number(e.target.value))}
        onDoubleClick={() => onVolume(id, 1)}
      />
      <span className="volume-value" aria-hidden="true">
        {Math.round(volume * 100)}
      </span>
    </div>
  );
}

export type MixerControls = Omit<
  ComponentProps<typeof MixerStrip>,
  "name" | "id"
>;

/** One row of the mixer: what the channel is, then its mute, solo and volume. */
export function MixerChannel({
  icon,
  name,
  id,
  detail,
  detailTitle,
  controls,
  children,
}: {
  icon: ReactNode;
  name: string;
  id: string;
  /** A short note beside the name, e.g. where the channel's sound comes from. */
  detail?: string;
  detailTitle?: string;
  controls: MixerControls;
  children?: ReactNode;
}) {
  return (
    <div className="mixer-channel">
      <div className="mixer-name">
        {icon}
        <span>{name}</span>
        {detail && <small title={detailTitle}>{detail}</small>}
      </div>
      <MixerStrip name={name} id={id} {...controls} />
      {children}
    </div>
  );
}
