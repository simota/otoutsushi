type TempoLabel = {
  group: SVGGElement;
  left: number;
  right: number;
  top: number;
  height: number;
  lane: number;
};

/** Stagger colliding tempo labels without changing their time-axis positions. */
export function arrangeTempoLabels(root: HTMLElement, scale: number) {
  let extraHeight = 0;
  let needsLegend = false;
  for (const svg of root.querySelectorAll<SVGSVGElement>("svg")) {
    for (const marker of svg.querySelectorAll("[data-tempo-legend-marker]"))
      marker.remove();
    const labels: TempoLabel[] = [];
    for (const text of svg.querySelectorAll<SVGTextElement>("text")) {
      if (!/^ = \d+(?:\.\d+)?$/.test(text.textContent ?? "")) continue;
      let group = text.parentElement as Element;
      const wrapped = group.matches("[data-tempo-label]");
      const note = wrapped
        ? group.firstElementChild
        : text.previousElementSibling;
      // alphaTab 1.8.4 emits its metronome note immediately before the BPM text.
      // Keep the two glyphs together; changing staff geometry here would break hit testing.
      if (!(note instanceof SVGGElement) || note.textContent !== "\uECA5")
        continue;
      if (!wrapped) {
        group = document.createElementNS("http://www.w3.org/2000/svg", "g");
        group.setAttribute("data-tempo-label", text.textContent!.trim());
        text.before(group);
        group.append(note, text);
      }
      group.removeAttribute("transform");
      group.removeAttribute("display");
      const bounds = text.getBBox();
      labels.push({
        group: group as SVGGElement,
        left: note.transform.baseVal.getItem(0).matrix.e,
        right: bounds.x + bounds.width,
        top: bounds.y,
        height: bounds.height,
        lane: 0,
      });
    }
    // Each row has its own tempo band, even if a renderer partial contains several rows.
    const rows: TempoLabel[][] = [];
    for (const label of labels) {
      const row = rows.find((r) => Math.abs(r[0].top - label.top) < 0.5);
      if (row) row.push(label);
      else rows.push([label]);
    }
    for (const row of rows) {
      row.sort((a, b) => a.left - b.left);
      const clusters: TempoLabel[][] = [];
      let end = -Infinity;
      for (const label of row) {
        if (label.left >= end + 6 * scale) clusters.push([]);
        clusters.at(-1)!.push(label);
        end = Math.max(end, label.right);
      }
      for (const cluster of clusters) {
        const ends: number[] = [];
        for (const label of cluster) {
          let lane = ends.findIndex((right) => label.left >= right + 6 * scale);
          if (lane < 0) lane = ends.length;
          label.lane = lane;
          ends[lane] = label.right;
        }
        if (ends.length > 4) {
          needsLegend = true;
          for (const label of row) label.group.setAttribute("display", "none");
          // Hundreds of close changes cannot fit on a printed staff system.
          // The complete map is provided as a paginating table below the score.
          const marker = document.createElementNS(
            "http://www.w3.org/2000/svg",
            "text",
          );
          marker.setAttribute("data-tempo-legend-marker", "");
          marker.setAttribute("x", String(Math.min(row[0].left, 35 * scale)));
          marker.setAttribute("y", String(row[0].top + row[0].height));
          marker.setAttribute("font-size", String(12 * scale));
          marker.textContent = "テンポ変更は一覧を参照";
          svg.append(marker);
          break;
        }
        // SVG text boxes use full font metrics for the music glyph. BPM text gives
        // a useful row height; leave room for the taller quarter-note stem as well.
        const height =
          Math.max(...cluster.map((l) => l.height)) * 1.4 + 3 * scale;
        const extra = (ends.length - 1) * height;
        extraHeight = Math.max(extraHeight, extra);
        for (const label of cluster) {
          const rise = (ends.length - 1 - label.lane) * height;
          label.group.setAttribute("transform", `translate(0 ${-rise})`);
        }
      }
    }
  }
  // Let alphaTab reserve the whitespace so notes, clicks and playback cursors
  // continue to share its own layout coordinates. Padding settings are unscaled.
  return { padding: Math.ceil(extraHeight / scale), needsLegend };
}
