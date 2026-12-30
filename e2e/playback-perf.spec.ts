import { test, expect, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { installProbe } from "./probe";
import { openOther } from "./nav";

// These tests work on the score; the app opens on the last tab a viewer chose.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("otoutsushi.view", "score"),
  );
});

// Measures how smooth playback stays while the player is operated: steady-state
// cost, mute/solo, part switching and speed changes on a realistic 4-minute,
// 3-part song (dense score, 1600-point waveform, separated stems).
// PERF_LABEL names the report written to .runtime/perf/report-<label>.json.

interface Sample {
  t: number;
  cur: number;
  paused: boolean;
  src: string;
  source: string;
  playing: boolean;
  busy: boolean;
  ready: boolean;
}
interface MediaEvent {
  type: string;
  t: number;
}
interface Collected {
  samples: Sample[];
  events: MediaEvent[];
  clicks: number[];
  longTasks: { t: number; d: number }[];
  frames: LongFrame[];
  now: number;
}
interface LongFrame {
  t: number;
  d: number;
  scripts: { url: string; fn: string; d: number }[];
}
type Counters = Record<string, number>;

let root: string;

function percentile(values: number[], q: number) {
  const sorted = [...values].sort((a, b) => a - b);
  return (
    sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * q))] ?? 0
  );
}

type Cdp = Awaited<ReturnType<ReturnType<Page["context"]>["newCDPSession"]>>;
async function counters(cdp: Cdp) {
  const { metrics } = await cdp.send("Performance.getMetrics");
  return Object.fromEntries(metrics.map((m) => [m.name, m.value])) as Counters;
}

function analyze(
  data: Collected,
  from: number,
  to: number,
  before: Counters,
  after: Counters,
  rate: number,
) {
  const s = data.samples.filter((x) => x.t >= from && x.t <= to);
  const seconds = (to - from) / 1000;
  const frames = s.slice(1).map((x, i) => x.t - s[i].t);
  // The transport is "advancing" when the chosen audio moves in step with the wall clock
  // (or, for the synthesized score, while playback is running).
  const advancing = s.slice(1).map((x, i) => {
    const previous = s[i];
    if (!x.playing) return false;
    if (x.source === "採譜音") return true;
    const dt = (x.t - previous.t) / 1000;
    return !x.paused && x.cur - previous.cur > 0.5 * rate * dt;
  });
  const stalls: number[] = [];
  let runStart = -1;
  advancing.forEach((ok, i) => {
    if (!ok && runStart < 0) runStart = i;
    if ((ok || i === advancing.length - 1) && runStart >= 0) {
      const end = ok ? s[i].t : s[i + 1].t;
      stalls.push(end - s[runStart].t);
      runStart = -1;
    }
  });
  const real = stalls.filter((d) => d >= 40);
  // How long the click took to change what is heard: the audio element switched files
  // and is advancing again.
  const swapped = advancing.findIndex(
    (ok, i) => ok && s[i + 1].src !== s[0].src,
  );
  // Time until the audio is advancing at all, e.g. after pressing play.
  const started = advancing.findIndex((ok) => ok);
  let jumps = 0;
  s.slice(1).forEach((x, i) => {
    const previous = s[i];
    if (x.paused || previous.paused) return;
    if (
      Math.abs(x.cur - previous.cur - ((x.t - previous.t) / 1000) * rate) > 0.15
    )
      jumps++;
  });
  const busy = s.filter((x) => x.busy);
  const notReady = s.filter((x) => !x.ready);
  const events: Counters = {};
  for (const e of data.events)
    if (e.t >= from && e.t <= to) events[e.type] = (events[e.type] ?? 0) + 1;
  const tasks = data.longTasks.filter((x) => x.t >= from && x.t <= to);
  const attribution = new Map<string, number>();
  for (const frame of data.frames)
    if (frame.t >= from && frame.t <= to)
      for (const script of frame.scripts) {
        const key = `${script.url.split("/").slice(-2).join("/")}#${script.fn}`;
        attribution.set(key, (attribution.get(key) ?? 0) + script.d);
      }
  const delta = (name: string) =>
    Math.round(((after[name] ?? 0) - (before[name] ?? 0)) * 1000);
  return {
    windowSec: Number(seconds.toFixed(2)),
    stallMs: Math.round(Math.max(0, ...real)),
    stalls: real.length,
    resumeMs: started < 0 ? null : Math.round(s[started + 1].t - s[0].t),
    effectMs: swapped < 0 ? null : Math.round(s[swapped + 1].t - s[0].t),
    jumps,
    controlsBusyMs: busy.length
      ? Math.round(busy.at(-1)!.t - Math.max(from, busy[0].t))
      : 0,
    scoreNotReadyMs: notReady.length
      ? Math.round(notReady.at(-1)!.t - notReady[0].t)
      : 0,
    audioEvents: events,
    fps: Number((frames.length / seconds).toFixed(1)),
    frameP95Ms: Math.round(percentile(frames, 0.95)),
    frameMaxMs: Math.round(Math.max(0, ...frames)),
    longFrameMs: Math.round(
      data.frames
        .filter((x) => x.t >= from && x.t <= to)
        .reduce((n, x) => n + x.d, 0),
    ),
    topScripts: [...attribution]
      .sort((a, b) => b[1] - a[1])
      .slice(0, 4)
      .map(([key, ms]) => `${Math.round(ms)}ms ${key}`),
    longTasks: tasks.length,
    longTaskMs: Math.round(tasks.reduce((n, x) => n + x.d, 0)),
    mainThreadMsPerSec: Math.round(delta("TaskDuration") / seconds),
    scriptMsPerSec: Math.round(delta("ScriptDuration") / seconds),
    layoutMsPerSec: Math.round(delta("LayoutDuration") / seconds),
    styleMsPerSec: Math.round(delta("RecalcStyleDuration") / seconds),
  };
}

test.beforeAll(() => {
  root = execFileSync(
    ".venv/bin/python",
    [
      "-c",
      `
from pathlib import Path
from tempfile import mkdtemp
import numpy as np
import soundfile as sf

from otoutsushi.fingering import assign
from otoutsushi.model import Project, Track, TUNINGS
from otoutsushi.storage import atomic_json
from tests.test_score import note
rate, seconds = 44100, 240
folder = Path('.runtime/e2e'); folder.mkdir(parents=True, exist_ok=True)
root = Path(mkdtemp(dir=folder, prefix='perf-'))
(root / 'audio').mkdir(); (root / 'analysis').mkdir()
t = np.arange(rate * seconds) / rate
rng = np.random.default_rng(7)
parts = [.08 * np.sin(2 * np.pi * f * t) + .01 * rng.standard_normal(len(t)) for f in (110, 220, 330)]
stereo = lambda sound: np.column_stack([sound, sound]).astype('float32')
sf.write(root / 'audio/original.wav', stereo(sum(parts)), rate, subtype='FLOAT')
beats = range(0, seconds * 960, 480)
layout = [
    ('Guitar', 'guitar', [[40, 55, 64]]),
    ('Bass', 'bass', [[28]]),
    ('Rhythm', 'guitar', [[45, 52, 57]]),
]
tracks = []
for index, (name, instrument, chords) in enumerate(layout):
    sf.write(root / f'analysis/{index}.wav', stereo(parts[index]), rate, subtype='FLOAT')
    notes = [note(pitch, tick, 480) for tick in beats for pitch in chords[0]]
    tracks.append(assign(Track(name=name, instrument=instrument, tuning=TUNINGS[instrument], stem=f'analysis/{index}.wav', notes=notes)))
waveform = list(np.abs(np.sin(np.arange(1600) / 37)) * .8 + .1)
project = Project(title='perf-song', duration_sec=seconds, audio_hash='perf', waveform=waveform, tracks=tracks)
atomic_json(root / 'project.json', project.model_dump())
print(root.resolve())
`,
    ],
    { encoding: "utf8" },
  ).trim();
});

test("playback stays smooth while parts are muted, soloed and switched", async ({
  page,
}) => {
  test.setTimeout(300_000);
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Performance.enable");
  await installProbe(page);
  await page.goto("/");
  await page.evaluate(() => {
    const m = {
      samples: [] as unknown[],
      events: [] as unknown[],
      clicks: [] as number[],
      longTasks: [] as unknown[],
      frames: [] as unknown[],
    };
    (window as unknown as { __m: typeof m }).__m = m;
    document.addEventListener(
      "click",
      () => m.clicks.push(performance.now()),
      true,
    );
    new PerformanceObserver((list) => {
      for (const e of list.getEntries())
        m.longTasks.push({ t: e.startTime, d: e.duration });
    }).observe({ type: "longtask", buffered: true });
    new PerformanceObserver((list) => {
      for (const e of list.getEntries() as unknown as {
        startTime: number;
        duration: number;
        scripts: {
          sourceURL: string;
          sourceFunctionName: string;
          duration: number;
        }[];
      }[])
        m.frames.push({
          t: e.startTime,
          d: e.duration,
          scripts: e.scripts.map((x) => ({
            url: x.sourceURL,
            fn: x.sourceFunctionName,
            d: x.duration,
          })),
        });
    }).observe({ type: "long-animation-frame", buffered: true });
    // Re-query only when React replaced an element, to keep the sampler itself cheap.
    const cache: Record<string, Element | null> = {};
    const find = (selector: string) => {
      const cached = cache[selector];
      if (cached?.isConnected) return cached;
      return (cache[selector] = document.querySelector(selector));
    };
    const tick = (now: number) => {
      // The player's own position reports, read by the probe.
      const report = (
        window as unknown as {
          __probe: { report: { frame: number; running: boolean } | null };
        }
      ).__probe.report;
      m.samples.push({
        t: now,
        cur: report ? report.frame / 44100 : -1,
        paused: !report?.running,
        src: "",
        source: find(".source-switch .active")?.textContent ?? "",
        playing:
          find("button.play-button")?.getAttribute("aria-label") === "一時停止",
        busy: !!(find(".part-mixer button") as HTMLButtonElement | null)
          ?.disabled,
        ready:
          (find("[data-testid=score]") as HTMLElement | null)?.dataset
            .tempoLayout === "ready",
      });
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  });

  const report: Record<
    string,
    ReturnType<typeof analyze> | { readyMs: number }
  > = {};
  const collected = () =>
    page.evaluate(
      () =>
        ({
          ...(window as unknown as { __m: Collected }).__m,
          now: performance.now(),
        }) as Collected,
    );
  async function measure(
    name: string,
    act: () => Promise<void>,
    settleMs = 2500,
    rate = 1,
  ) {
    const before = await counters(cdp);
    const started = (await collected()).now;
    await act();
    await page.waitForTimeout(settleMs);
    const after = await counters(cdp);
    const data = await collected();
    // Measure from the click itself, not from Playwright's action latency.
    const click = data.clicks.filter((t) => t >= started).at(0) ?? started;
    report[name] = analyze(data, click, data.now, before, after, rate);
  }
  const button = (name: string) =>
    page.getByRole("button", { name, exact: true });
  const score = page.getByTestId("score");

  const opened = Date.now();
  page.once("dialog", (dialog) => dialog.accept(root));
  await openOther(page);
  await expect(page.locator(".audio-panel h1")).toHaveText("perf-song");
  await expect(score).toHaveAttribute("data-tempo-layout", "ready", {
    timeout: 90_000,
  });
  report.load = { readyMs: Date.now() - opened };

  // Harness floor: the same counters while nothing is playing.
  await measure("idle", async () => {}, 3000);

  await measure("play-start", () => button("再生").click(), 2500);
  await measure("steady", async () => {}, 4000);

  await measure("mute", () => button("M Guitarをミュート").click(), 6000);
  await measure("unmute", () => button("M Guitarをミュート").click(), 4000);
  await measure(
    "mute-cached",
    () => button("M Guitarをミュート").click(),
    4000,
  );
  await measure("mute-second", () => button("M Bassをミュート").click(), 6000);
  await measure(
    "unmute-partial",
    () => button("M Guitarをミュート").click(),
    6000,
  );
  await measure("unmute-all", () => button("M Bassをミュート").click(), 4000);
  await measure("solo", () => button("S Guitarをソロ").click(), 3000);
  await measure("solo-switch", () => button("S Bassをソロ").click(), 3000);
  await measure("solo-off", () => button("S Bassをソロ").click(), 3000);
  await button("原音").click();
  await page.waitForTimeout(1500);

  // A part switch that stops playback is itself the finding; resume so later scenarios run.
  const resume = async () => {
    const play = page.getByRole("button", { name: "再生", exact: true });
    if (await play.isVisible()) await play.click();
    await page.waitForTimeout(800);
  };
  await measure(
    "part-switch",
    () =>
      page
        .getByRole("combobox", { name: "パート", exact: true })
        .selectOption({ index: 1 })
        .then(() => {}),
    4000,
  );
  await resume();
  await measure(
    "part-switch-back",
    () =>
      page
        .getByRole("combobox", { name: "パート", exact: true })
        .selectOption({ index: 0 })
        .then(() => {}),
    4000,
  );
  await resume();
  await measure(
    "rate-change",
    () =>
      page
        .getByLabel("再生速度")
        .selectOption("0.75")
        .then(() => {}),
    3000,
    0.75,
  );
  await page.getByLabel("再生速度").selectOption("1");
  await page.waitForTimeout(1000);
  await measure(
    "metronome",
    () => page.getByTitle("メトロノーム").click(),
    3000,
  );

  await button("一時停止").click();
  await page.waitForTimeout(500);
  await measure("resume", () => button("再生").click(), 2000);

  const waveform = (await page.locator(".waveform").boundingBox())!;
  await measure(
    "seek",
    () =>
      page
        .locator(".waveform")
        .click({ position: { x: waveform.width * 0.4, y: 40 } }),
    2500,
  );

  // Loop the whole song and measure the wrap from three seconds before the end.
  await page.getByRole("combobox", { name: "ループ範囲" }).selectOption("song");
  await page
    .locator(".waveform")
    .click({ position: { x: waveform.width * 0.985, y: 40 } });
  await measure("loop-wrap", async () => {}, 6000);
  await page.getByRole("combobox", { name: "ループ範囲" }).selectOption("off");

  const label = process.env.PERF_LABEL ?? "run";
  mkdirSync(".runtime/perf", { recursive: true });
  writeFileSync(
    `.runtime/perf/report-${label}.json`,
    JSON.stringify(report, null, 2),
  );
  console.log(`PERF ${label}\n${JSON.stringify(report, null, 1)}`);

  // Guards against regressing to the state before playback was reworked (recorded in
  // docs/validation.md at commit 1a119fa): whole-app re-rendering every frame, a locked UI, silence
  // while the mix changes, and restarts on unrelated changes.
  const at = (name: string) => report[name] as ReturnType<typeof analyze>;
  expect(at("steady").scriptMsPerSec).toBeLessThan(250);
  expect(at("steady").longTasks).toBeLessThanOrEqual(2);
  for (const name of ["mute", "mute-second", "unmute-partial", "solo"]) {
    expect(at(name).controlsBusyMs, `${name} keeps the controls usable`).toBe(
      0,
    );
    expect(at(name).stallMs, `${name} does not silence playback`).toBeLessThan(
      400,
    );
  }
  // A mute or solo is a gain change in the player: its effect on the sound is measured
  // in playback-continuity.spec.ts.
  for (const name of [
    "part-switch",
    "part-switch-back",
    "rate-change",
    "metronome",
  ])
    expect(at(name).stallMs, `${name} keeps playing`).toBeLessThan(400);
  expect(at("play-start").resumeMs).toBeLessThan(1000);
});
