import OtoutsushiKit
import SwiftUI

/// The chord sheet bar by bar with section names and the words sung in each bar, the
/// bar being played highlighted and followed. Tapping a bar moves playback there.
struct ChordSheetView: View {
    let session: SongSession

    var body: some View {
        // Read here: notation, part and key. The playhead is read only by the grid below,
        // so the bars are laid out again only when the naming changes.
        let naming = session.naming
        if session.project.chords.isEmpty, session.project.lyrics.isEmpty {
            ContentUnavailableView("コード譜がありません", systemImage: "music.note", description: Text("デスクトップ版で採譜すると、小節ごとのコード譜が表示されます。"))
        } else {
            SheetGrid(session: session, caption: naming.sheetCaption, bars: ChordSheetModel.bars(session.project) { naming.sheetName($0) })
        }
    }
}

struct SheetGrid: View {
    let session: SongSession
    let caption: String
    let bars: [SheetBar]
    @State private var follow = true

    var body: some View {
        let playing = max(0, Timeline.currentIndex(bars.map(\.start), session.currentTime + 0.01))
        ScrollViewReader { proxy in
            ScrollView {
                if !caption.isEmpty {
                    Text(caption).font(.footnote).foregroundStyle(.secondary).padding(.top, 4)
                }
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 4), count: ChordSheetModel.barsPerRow), alignment: .leading, spacing: 4) {
                    ForEach(bars) { bar in
                        BarCell(bar: bar, current: bar.index == playing)
                            .equatable()
                            .id(bar.index)
                            .onTapGesture { session.seek(to: bar.start) }
                            .accessibilityAddTraits(.isButton)
                    }
                }
                .padding(.horizontal)
            }
            .onChange(of: playing) { _, index in
                guard follow, session.playing else { return }
                withAnimation(.easeInOut(duration: 0.2)) { proxy.scrollTo(index, anchor: .center) }
            }
            .overlay(alignment: .bottomTrailing) {
                Toggle(isOn: $follow) { Image(systemName: "arrow.down.to.line") }
                    .toggleStyle(.button)
                    .padding()
                    .accessibilityLabel("再生位置に合わせてスクロール")
            }
        }
    }
}

struct BarCell: View, Equatable {
    let bar: SheetBar
    let current: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 4) {
                Text(bar.measure == 0 ? "弱起" : "\(bar.measure)").font(.caption2).foregroundStyle(.secondary)
                if let section = bar.section {
                    Text(section).font(.caption2.bold()).padding(.horizontal, 4)
                        .background(Color.accentColor.opacity(0.2), in: Capsule())
                }
            }
            Text(bar.chords.isEmpty ? " " : bar.chords.map { c in c.position.map { "\(c.name)(\($0))" } ?? c.name }.joined(separator: " "))
                .font(.headline)
                .foregroundStyle(bar.chords.allSatisfy(\.carried) ? .secondary : .primary)
                .lineLimit(2)
                .minimumScaleFactor(0.6)
            if let lyrics = bar.lyrics {
                Text(lyrics).font(.caption).lineLimit(2).foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, minHeight: 58, alignment: .topLeading)
        .padding(6)
        .background(current ? Color.accentColor.opacity(0.18) : Color.secondary.opacity(0.06), in: RoundedRectangle(cornerRadius: 6))
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(bar.measure == 0 ? "弱起" : "\(bar.measure)小節")、\(bar.chords.map(\.name).joined(separator: "、"))\(bar.lyrics.map { "、\($0)" } ?? "")")
    }
}

/// Lyrics line by line; the line being sung is large. Tapping a line moves there.
struct LyricsView: View {
    let session: SongSession

    var body: some View {
        let lines = Timeline.sortedLyrics(session.project)
        let i = Timeline.currentIndex(lines.map(\.startSec), session.currentTime)
        if lines.isEmpty {
            ContentUnavailableView("歌詞がありません", systemImage: "text.quote", description: Text("歌詞の認識と同期はデスクトップ版で行えます。"))
        } else {
            ScrollViewReader { proxy in
                List(Array(lines.enumerated()), id: \.element.id) { k, line in
                    Button { session.seek(to: line.startSec) } label: {
                        HStack(alignment: .firstTextBaseline) {
                            Text(Theory.timeLabel(line.startSec)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                            Text(line.text)
                                .font(k == i ? .title3.bold() : .body)
                                .foregroundStyle(k == i ? .primary : .secondary)
                        }
                    }
                    .buttonStyle(.plain)
                    .id(line.id)
                }
                .listStyle(.plain)
                .onChange(of: i) { _, index in
                    if lines.indices.contains(index), session.playing {
                        withAnimation { proxy.scrollTo(lines[index].id, anchor: .center) }
                    }
                }
            }
        }
    }
}

/// The selected guitar or bass part as text TAB (the desktop's TAB export), or the drum
/// part as drum TAB, scrolled sideways in a monospaced font.
struct TabTextView: View {
    let session: SongSession

    var body: some View {
        let p = session.project
        if let track = session.track, track.instrument != .vocals {
            let text = (try? track.instrument == .drums ? TextExport.drumTab(p, track: track) : TextExport.asciiTab(p, track: track)) ?? ""
            ScrollView([.vertical, .horizontal]) {
                Text(text)
                    .font(.system(.footnote, design: .monospaced))
                    .textSelection(.enabled)
                    .fixedSize()
                    .padding()
            }
            .accessibilityLabel("\(track.name)のTAB譜")
        } else {
            ContentUnavailableView(
                "TAB譜がありません", systemImage: "guitars",
                description: Text(p.tracks.isEmpty ? "未解析の曲です。" : "右上の「コードの表記」でギター・ベース・ドラムのパートを選んでください。"))
        }
    }
}
