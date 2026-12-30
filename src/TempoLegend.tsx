import { measureNumber, scoreStart, type Project } from "./types";

export function TempoLegend({ project }: { project: Project }) {
  const start = scoreStart(project);
  const points = [
    {
      tick: start,
      bpm: [...project.tempo_map].reverse().find((p) => p.tick <= start)!.bpm,
    },
    ...project.tempo_map.filter((p) => p.tick > start),
  ];
  const beatTicks = 1920 / project.beat_type;
  return (
    <section className="tempo-legend" aria-label="テンポ変更一覧">
      <h3>テンポ変更一覧</h3>
      <p>
        密集するテンポ記号はこの一覧で表示しています。BPMは四分音符基準です。
      </p>
      <table aria-label="テンポ変更一覧">
        <thead>
          <tr>
            <th scope="col">小節</th>
            <th scope="col">拍</th>
            <th scope="col">BPM</th>
          </tr>
        </thead>
        <tbody>
          {points.map((point) => {
            const measure = measureNumber(project, point.tick);
            const beat =
              (point.tick % (project.beats * beatTicks)) / beatTicks + 1;
            return (
              <tr key={point.tick}>
                <td>{measure === 0 ? "弱起" : measure}</td>
                <td>
                  {beat.toLocaleString("ja-JP", { maximumFractionDigits: 4 })}
                </td>
                <td>{point.bpm}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
