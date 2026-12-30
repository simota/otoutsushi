import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import { TempoLegend } from "./TempoLegend";
import type { Project } from "./types";

it.each([
  {
    beats: 4,
    beat_type: 4,
    pickup_ticks: 0,
    tempo_map: [
      { tick: 0, bpm: 120 },
      { tick: 1, bpm: 100.5 },
      { tick: 480, bpm: 90 },
      { tick: 1920, bpm: 130 },
    ],
    expected: [
      ["1", "1", "120"],
      ["1", "1.0021", "100.5"],
      ["1", "2", "90"],
      ["2", "1", "130"],
    ],
  },
  {
    beats: 4,
    beat_type: 4,
    pickup_ticks: 480,
    tempo_map: [
      { tick: 0, bpm: 120 },
      { tick: 1000, bpm: 110 },
      { tick: 1440, bpm: 100 },
      { tick: 1441, bpm: 99 },
      { tick: 1920, bpm: 90 },
    ],
    expected: [
      ["弱起", "4", "100"],
      ["弱起", "4.0021", "99"],
      ["1", "1", "90"],
    ],
  },
  {
    beats: 6,
    beat_type: 8,
    pickup_ticks: 240,
    tempo_map: [
      { tick: 0, bpm: 120 },
      { tick: 1000, bpm: 110 },
      { tick: 1201, bpm: 100 },
      { tick: 1440, bpm: 90 },
    ],
    expected: [
      ["弱起", "6", "110"],
      ["弱起", "6.0042", "100"],
      ["1", "1", "90"],
    ],
  },
])(
  "lists exact beat positions and carried tempo in $beats/$beat_type, pickup $pickup_ticks",
  ({ expected, ...values }) => {
    const p = values as Project;
    const before = structuredClone(p);
    const html = renderToStaticMarkup(
      createElement(TempoLegend, { project: p }),
    );
    const body = html.split("<tbody>")[1].split("</tbody>")[0];
    const rows = [...body.matchAll(/<tr>(.*?)<\/tr>/g)].map((row) =>
      [...row[1].matchAll(/<td>(.*?)<\/td>/g)].map((cell) => cell[1]),
    );
    expect(rows).toEqual(expected);
    expect(p).toEqual(before);
  },
);
