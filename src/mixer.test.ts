import { expect, it } from "vitest";
import {
  channelGains,
  instrumentsOf,
  partsPlaying,
  type MixerChannel,
} from "./mixer";
import type { Track } from "./types";

const channels: MixerChannel[] = [
  { id: "other", tracks: [], path: "other.wav" },
  { id: "g", tracks: ["g", "copy"], path: "g.wav" },
  { id: "b", tracks: ["b"], path: "b.wav" },
];

it("applies volumes, mutes and a solo to each channel", () => {
  const volumes = { g: 0.5, other: 0.8 };
  expect(channelGains(channels, { volumes, muted: [], solo: null })).toEqual([
    0.8, 0.5, 1,
  ]);
  expect(
    channelGains(channels, { volumes, muted: ["b", "other"], solo: null }),
  ).toEqual([0, 0.5, 0]);
  expect(channelGains(channels, { volumes, muted: ["g"], solo: "b" })).toEqual([
    0, 0, 1,
  ]);
  expect(channelGains(channels, { volumes, muted: [], solo: "other" })).toEqual(
    [0.8, 0, 0],
  );
});

it("keeps a shared stem audible while either of its parts is", () => {
  expect(
    channelGains(channels, { volumes: {}, muted: ["g"], solo: null })[1],
  ).toBe(1);
  expect(
    channelGains(channels, {
      volumes: {},
      muted: ["g", "copy"],
      solo: null,
    })[1],
  ).toBe(0);
  expect(
    channelGains([{ id: "original", tracks: [], path: "o.wav" }], {
      volumes: {},
      muted: [],
      solo: "g",
    }),
  ).toEqual([1]);
});

it("carries muted instruments over to a song whose parts have other ids", () => {
  const part = (id: string, instrument: Track["instrument"]) =>
    ({ id, instrument }) as Track;
  const first = [part("g1", "guitar"), part("g2", "guitar"), part("b", "bass")];
  const muted = instrumentsOf(first, ["g1", "g2"]);
  expect(muted).toEqual(["guitar"]);
  expect(instrumentsOf(first, [])).toEqual([]);
  const next = [part("x", "bass"), part("y", "guitar"), part("z", "drums")];
  expect(partsPlaying(next, muted)).toEqual(["y"]);
  expect(partsPlaying(next, [])).toEqual([]);
});
