import OtoutsushiKit
import SwiftUI

/// The current chord (with its shape on a guitar part) and the next, the chord lane
/// moving with the playhead, the lyric line being sung and the song's sections to loop.
struct PlayerPanel: View {
    let session: SongSession

    var body: some View {
        let p = session.project
        let naming = session.naming
        ScrollView {
            VStack(spacing: 16) {
                if let problem = session.mixerProblem {
                    Label(problem, systemImage: "exclamationmark.triangle").font(.footnote).foregroundStyle(.orange)
                }
                if p.chords.isEmpty {
                    ContentUnavailableView(
                        "コードがありません", systemImage: "music.quarternote.3",
                        description: Text(p.isAnalysed ? "この曲にはコードが推定されていません。" : "未解析の曲です。デスクトップ版で採譜すると、コード・歌詞・構成が表示されます。"))
                } else {
                    NowPlayingChords(session: session, naming: naming, spans: Timeline.chordSpans(p), bars: Timeline.barTimes(p))
                }
                CurrentLyric(session: session, lines: Timeline.sortedLyrics(p))
                if !p.sections.isEmpty { SectionList(session: session, sections: Timeline.sectionSpans(p)) }
            }
            .padding()
        }
    }
}

/// Reads the playhead; the spans are computed once by the panel above.
struct NowPlayingChords: View {
    let session: SongSession
    let naming: ChordNaming
    let spans: [ChordSpan]
    let bars: [Double]

    var body: some View {
        let index = Timeline.currentIndex(spans.map(\.start), session.currentTime)
        let now = spans.indices.contains(index) ? spans[index] : nil
        let next = spans.indices.contains(index + 1) ? spans[index + 1] : nil
        HStack(alignment: .top, spacing: 24) {
            ChordCard(title: "現在のコード", name: now.map { naming.playerName($0.chord) }, diagram: now.flatMap { naming.playerDiagram($0.chord) }, large: true)
            ChordCard(title: "次", name: next.map { naming.playerName($0.chord) }, diagram: next.flatMap { naming.playerDiagram($0.chord) }, large: false)
        }
        .frame(maxWidth: .infinity)
        ChordLane(session: session, spans: spans, bars: bars, naming: naming)
            .frame(height: 44)
    }
}

struct ChordCard: View {
    let title: String
    let name: String?
    let diagram: Voicing?
    let large: Bool

    var body: some View {
        VStack(spacing: 6) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(name ?? "—")
                .font(large ? .system(size: 44, weight: .bold, design: .rounded) : .title.bold())
                .minimumScaleFactor(0.5)
                .lineLimit(1)
            if let diagram {
                ChordDiagramView(voicing: diagram).frame(width: large ? 132 : 88, height: large ? 92 : 62)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(title)：\(name.map(spoken) ?? "なし")")
    }

    /// VoiceOver reads ♯ and ♭ as words.
    func spoken(_ name: String) -> String {
        name.replacingOccurrences(of: "♯", with: "シャープ").replacingOccurrences(of: "♭", with: "フラット")
    }
}

/// Horizontal chord box, as in Japanese songbooks: nut on the left, frets to the right,
/// 1st string on top and 6th at the bottom (src/ChordDiagram.tsx).
struct ChordDiagramView: View {
    let voicing: Voicing
    static let frets = 5

    var body: some View {
        Canvas { context, size in
            let fretted = voicing.frets.filter { $0 > 0 }
            let first = (fretted.max() ?? 0) <= Self.frets ? 1 : (fretted.min() ?? 1)
            let left: CGFloat = 14, top: CGFloat = first > 1 ? 14 : 6
            let fretGap = (size.width - left - 4) / CGFloat(Self.frets)
            let stringGap = (size.height - top - 6) / 5
            let y = { (s: Int) in top + CGFloat(5 - s) * stringGap }
            let x = { (fret: Int) in left + (CGFloat(fret - first) + 0.5) * fretGap }
            let ink = GraphicsContext.Shading.color(.primary)
            if first == 1 {
                context.fill(Path(CGRect(x: left - 3, y: y(5), width: 3, height: stringGap * 5)), with: ink)
            } else {
                context.draw(Text("\(first)").font(.system(size: 10)), at: CGPoint(x: x(first), y: top - 7))
            }
            var grid = Path()
            for i in 0...Self.frets {
                grid.move(to: CGPoint(x: left + CGFloat(i) * fretGap, y: y(5)))
                grid.addLine(to: CGPoint(x: left + CGFloat(i) * fretGap, y: y(0)))
            }
            for s in 0..<6 {
                grid.move(to: CGPoint(x: left, y: y(s)))
                grid.addLine(to: CGPoint(x: left + CGFloat(Self.frets) * fretGap, y: y(s)))
            }
            context.stroke(grid, with: .color(.secondary), lineWidth: 1)
            let barreStrings = voicing.frets.indices.filter { voicing.frets[$0] == voicing.barre }
            if let barre = voicing.barre, barreStrings.count > 1, let lo = barreStrings.min(), let hi = barreStrings.max() {
                let r = CGRect(x: x(barre) - 5, y: y(hi) - 5, width: 10, height: y(lo) - y(hi) + 10)
                context.fill(Path(roundedRect: r, cornerRadius: 5), with: ink)
            }
            for (s, f) in voicing.frets.enumerated() {
                if f < 0 {
                    context.draw(Text("×").font(.system(size: 10)), at: CGPoint(x: left - 9, y: y(s)))
                } else if f == 0 {
                    context.stroke(Path(ellipseIn: CGRect(x: left - 13, y: y(s) - 4, width: 8, height: 8)), with: ink, lineWidth: 1)
                } else if f != voicing.barre || barreStrings.count <= 1 {
                    context.fill(Path(ellipseIn: CGRect(x: x(f) - 5, y: y(s) - 5, width: 10, height: 10)), with: ink)
                }
            }
        }
        .accessibilityHidden(true)
    }
}

/// Chords scrolling past a fixed line at the playhead. Tapping one moves there.
struct ChordLane: View {
    let session: SongSession
    let spans: [ChordSpan]
    let bars: [Double]
    let naming: ChordNaming
    static let pointsPerSecond: CGFloat = 70
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        GeometryReader { geo in
            let center = geo.size.width / 3
            // With reduced motion the lane steps once per bar instead of gliding.
            let t = reduceMotion ? (bars.last { $0 <= session.currentTime } ?? 0) : session.currentTime
            let visible = spans.filter {
                let left = center + CGFloat($0.start - t) * Self.pointsPerSecond
                return left < geo.size.width && left + CGFloat($0.end - $0.start) * Self.pointsPerSecond > 0
            }
            ZStack(alignment: .leading) {
                ForEach(visible, id: \.chord.id) { span in
                    Button { session.seek(to: span.start) } label: {
                        Text(naming.playerName(span.chord))
                            .font(.callout.bold())
                            .lineLimit(1)
                            .padding(.horizontal, 6)
                            .frame(width: max(8, CGFloat(span.end - span.start) * Self.pointsPerSecond - 3), height: 36, alignment: .leading)
                            .background(Color.accentColor.opacity(0.15), in: RoundedRectangle(cornerRadius: 6))
                    }
                    .buttonStyle(.plain)
                    .offset(x: center + CGFloat(span.start - t) * Self.pointsPerSecond)
                }
                Rectangle().fill(Color.red).frame(width: 2, height: 44).offset(x: center)
            }
            .frame(width: geo.size.width, height: 44, alignment: .leading)
            .clipped()
        }
        .accessibilityHidden(true)
    }
}

struct CurrentLyric: View {
    let session: SongSession
    let lines: [LyricLine]

    var body: some View {
        let i = Timeline.currentIndex(lines.map(\.startSec), session.currentTime)
        if !lines.isEmpty {
            VStack(spacing: 6) {
                Text(lines.indices.contains(i) && session.currentTime <= lines[i].endSec + 1 ? lines[i].text : " ")
                    .font(.title3.bold())
                    .multilineTextAlignment(.center)
                Text(lines.indices.contains(i + 1) ? lines[i + 1].text : " ")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
            }
            .frame(maxWidth: .infinity)
            .accessibilityElement(children: .combine)
        }
    }
}

/// The form: jump to a section, or loop it.
struct SectionList: View {
    let session: SongSession
    let sections: [SectionSpan]

    var body: some View {
        let current = Timeline.currentIndex(sections.map(\.span.start), session.currentTime)
        VStack(alignment: .leading, spacing: 0) {
            Text("曲の構成").font(.headline).padding(.bottom, 6)
            ForEach(Array(sections.enumerated()), id: \.element.id) { i, item in
                HStack {
                    Button { session.seek(to: item.span.start) } label: {
                        HStack {
                            Text(item.section.label).fontWeight(i == current ? .bold : .regular)
                            Spacer()
                            Text(Theory.timeLabel(item.span.start)).monospacedDigit().foregroundStyle(.secondary)
                        }
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    Button {
                        session.loop = item.span
                        session.seek(to: item.span.start)
                    } label: {
                        Image(systemName: session.loop == item.span ? "repeat.circle.fill" : "repeat")
                    }
                    .accessibilityLabel("\(item.section.label)を繰り返す")
                }
                .padding(.vertical, 8)
                Divider()
            }
        }
    }
}
