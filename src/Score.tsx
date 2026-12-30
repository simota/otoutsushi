import { useCallback, useEffect, useRef, useState } from "react";
import * as alphaTab from "@coderline/alphatab";
import type { Project } from "./types";
import { playhead } from "./playhead";
import { messageOf } from "./bridge";
import { scoreStart, ticks } from "./types";
import { displayScore } from "./scoreModel";
import { arrangeTempoLabels } from "./tempoLayout";
import { TempoLegend } from "./TempoLegend";

export function Score({
  xml,
  trackIndex,
  project,
  onSelect,
  onReady,
  chordOffsets = [],
}: {
  xml: string;
  trackIndex: number;
  project: Project;
  onSelect: (id: string) => void;
  onReady?: () => void;
  /** Per track semitones for naming chord symbols as played (see shapeOffset). */
  chordOffsets?: number[];
}) {
  const element = useRef<HTMLDivElement>(null);
  const api = useRef<alphaTab.AlphaTabApi | null>(null);
  const scoreCache = useRef<{
    xml: string;
    print: boolean;
    chords: string;
    score: ReturnType<typeof displayScore>;
  } | null>(null);
  const tempoPadding = useRef(0);
  const cursorFrame = useRef(0);
  const current = useRef({ project, trackIndex, onSelect });
  current.current = { project, trackIndex, onSelect };
  const [error, setError] = useState("");
  const [needsLegend, setNeedsLegend] = useState(false);
  const printMode = trackIndex < 0;
  const syncPosition = useCallback(() => {
    const instance = api.current;
    const root = element.current;
    const { project: p, trackIndex: index } = current.current;
    const seconds = playhead.get();
    if (!instance || !root || index < 0 || root.dataset.tempoLayout !== "ready")
      return;
    instance.tickPosition = Math.max(
      0,
      Math.round((ticks(p, seconds) - scoreStart(p)) * 2),
    );
  }, []);
  // Replace the API when the rendered model changes so old worker replies cannot reach it.
  useEffect(() => {
    const root = element.current;
    if (!root) return;
    const instance = new alphaTab.AlphaTabApi(root, {
      core: {
        fontDirectory: "/font/",
        useWorkers: true,
        enableLazyLoading: false,
      },
      // Print (all parts) packs A4 width like engraved parts; the editor keeps 3 large bars.
      display: printMode
        ? { scale: 0.7, barsPerRow: -1 }
        : { scale: 0.95, barsPerRow: 3 },
      // App plays the audio itself; alphaTab only follows the given position.
      player: {
        playerMode: printMode
          ? alphaTab.PlayerMode.Disabled
          : alphaTab.PlayerMode.EnabledExternalMedia,
        enableCursor: true,
        enableUserInteraction: true,
        scrollMode: alphaTab.ScrollMode.Off,
      },
    });
    api.current = instance;
    let layoutFrame = 0;
    const scrollToCursor = () => {
      if (cursorFrame.current) return;
      cursorFrame.current = requestAnimationFrame(() => {
        cursorFrame.current = 0;
        if (
          api.current !== instance ||
          current.current.trackIndex < 0 ||
          root.dataset.tempoLayout !== "ready"
        )
          return;
        const bar = root.querySelector(".at-cursor-bar");
        const box = root.parentElement;
        if (!bar || !box) return;
        const b = bar.getBoundingClientRect();
        const v = box.getBoundingClientRect();
        const bottom = Math.min(
          v.bottom,
          document.querySelector(".transport")?.getBoundingClientRect().top ??
            window.innerHeight,
        );
        if (b.top < v.top || b.bottom > bottom)
          box.scrollTop += b.top - v.top - 24;
      });
    };
    // A seek updates alphaTab's cursor across multiple frames. Follow the
    // actual geometry changes instead of measuring the previous cursor.
    const cursorObserver = new MutationObserver((changes) => {
      if (
        changes.some((change) =>
          (change.target as Element).classList.contains("at-cursor-bar"),
        )
      )
        scrollToCursor();
    });
    cursorObserver.observe(root, {
      attributes: true,
      subtree: true,
      attributeFilter: ["style"],
    });
    instance.error.on((e) => setError(messageOf(e)));
    instance.renderStarted.on(() => {
      cancelAnimationFrame(layoutFrame);
      cancelAnimationFrame(cursorFrame.current);
      cursorFrame.current = 0;
      element.current?.removeAttribute("data-tempo-layout");
    });
    instance.renderFinished.on(() => {
      // Partial SVGs are inserted by the renderer's animation frame. Measure
      // after that batch, and finish print readiness only after spacing settles.
      layoutFrame = requestAnimationFrame(() => {
        layoutFrame = requestAnimationFrame(() => {
          if (!element.current || api.current !== instance) return;
          const { padding: extra, needsLegend: dense } = arrangeTempoLabels(
            element.current,
            instance.settings.display.scale,
          );
          if (extra > tempoPadding.current) {
            tempoPadding.current = extra;
            instance.settings.display.firstSystemPaddingTop = extra;
            instance.settings.display.systemPaddingTop = 10 + extra;
            instance.updateSettings();
            instance.render();
            return;
          }
          setNeedsLegend(dense);
          // alphaTab 1.8.4 draws bar.index + 1 even when MusicXML starts at 0.
          // Its number glyph alone has two trailing spaces. Keep model indices
          // intact for playback and adjust only those rendered labels.
          for (const text of element.current?.querySelectorAll<SVGTextElement>(
            "svg text",
          ) ?? []) {
            const original =
              text.dataset.measureNumber ?? text.textContent ?? "";
            if (!/^\d+  $/.test(original)) continue;
            text.dataset.measureNumber = original;
            const number =
              Number(original) - (current.current.project.pickup_ticks ? 1 : 0);
            text.textContent = number ? `${number}  ` : "";
          }
          element.current.dataset.tempoLayout = "ready";
          syncPosition();
          scrollToCursor();
          onReady?.();
        });
      });
    });
    instance.beatMouseDown.on((beat) => {
      const {
        project: p,
        trackIndex: index,
        onSelect: select,
      } = current.current;
      const track = p.tracks[index];
      if (!track?.notes.length) return;
      const tick = beat.absolutePlaybackStart / 2 + scoreStart(p); // alphaTab uses 960 PPQ.
      const closest = track.notes.reduce((a, b) =>
        Math.abs(a.start_tick - tick) < Math.abs(b.start_tick - tick) ? a : b,
      );
      select(closest.id);
    });
    return () => {
      cancelAnimationFrame(layoutFrame);
      cancelAnimationFrame(cursorFrame.current);
      cursorFrame.current = 0;
      cursorObserver.disconnect();
      instance.destroy();
      api.current = null;
    };
  }, [syncPosition, xml, printMode]);
  useEffect(() => {
    setError("");
    const chords = chordOffsets.join();
    if (xml && api.current) {
      try {
        tempoPadding.current = 0;
        api.current.settings.display.firstSystemPaddingTop = 0;
        api.current.settings.display.systemPaddingTop = 10;
        api.current.updateSettings();
        const cached = scoreCache.current;
        const score =
          cached?.xml === xml &&
          cached.print === printMode &&
          cached.chords === chords
            ? cached.score
            : displayScore(xml, api.current.settings, printMode, chordOffsets);
        scoreCache.current = { xml, print: printMode, chords, score };
        api.current.renderScore(
          score,
          printMode ? score.tracks.map((t) => t.index) : [trackIndex],
        );
      } catch (e) {
        setError(messageOf(e));
      }
    }
  }, [xml, trackIndex, chordOffsets.join()]);
  useEffect(() => {
    syncPosition();
  }, [project, syncPosition]);
  // The cursor follows the playhead without re-rendering this component every frame.
  useEffect(() => playhead.subscribe(syncPosition), [syncPosition]);
  return (
    <>
      <div className="score-paper" ref={element} data-testid="score" />
      {needsLegend && <TempoLegend project={project} />}
      {error && (
        <p role="alert" className="error">
          譜面の表示に失敗しました: {error}
        </p>
      )}
    </>
  );
}
