import OtoutsushiKit
import SwiftUI

/// Above a song played from a playlist: where in it the song is, the previous and next
/// songs, and the countdown before the next one starts. Tapping it opens the setlist.
struct SetlistStrip: View {
    let player: SongPlayer
    @Environment(LibraryModel.self) private var library
    @Binding var showSetlist: Bool

    var body: some View {
        if let list = player.playlist, let index = list.items.firstIndex(where: { $0.root == player.root }) {
            HStack(spacing: 4) {
                Button { player.skip(-1) } label: { Image(systemName: "backward.end.fill") }
                    .disabled(player.neighbour(-1) == nil)
                    .accessibilityLabel("前の曲")
                Button { showSetlist = true } label: {
                    VStack(spacing: 1) {
                        Text("\(list.name)  \(index + 1) / \(list.items.count)")
                            .font(.caption.bold())
                            .lineLimit(1)
                        status.font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(.plain)
                .accessibilityIdentifier("setlist")
                .accessibilityHint("プレイリストの曲を表示します")
                Button { player.skip(1) } label: { Image(systemName: "forward.end.fill") }
                    .disabled(player.neighbour(1) == nil)
                    .accessibilityLabel("次の曲")
            }
            .buttonStyle(.borderless)
            .padding(.horizontal)
            .padding(.vertical, 6)
            .background(.bar)
        }
    }

    @ViewBuilder
    var status: some View {
        if let until = player.waitUntil {
            TimelineView(.periodic(from: .now, by: 1)) { context in
                Text("次の曲まで \(max(1, Int(until.timeIntervalSince(context.date).rounded(.up))))秒")
                    .foregroundStyle(.orange)
                    .monospacedDigit()
            }
            .accessibilityLabel("次の曲は\(max(1, Int(until.timeIntervalSinceNow.rounded(.up))))秒後に始まります")
        } else if let next = player.step(1), next.root != player.root {
            Text("次は「\(library.title(next))」")
        } else if player.step(1) != nil {
            Text("この曲を繰り返します")
        } else {
            Text("最後の曲")
        }
    }

    func title(_ item: PlaylistItem) -> String { library.title(item) }
}

/// The setlist being played: every song to switch to, the time left, whether it starts
/// again after its last song, and the settings saved for this song.
struct SetlistView: View {
    @Bindable var player: SongPlayer
    @Environment(LibraryModel.self) private var library
    @Environment(\.dismiss) private var dismiss
    @State private var gapSeconds = 0
    @State private var gapCountIn = false

    var body: some View {
        NavigationStack {
            if let list = player.playlist {
                content(list)
            } else {
                ContentUnavailableView("プレイリストがありません", systemImage: "music.note.list", description: Text("このプレイリストは削除されました。"))
            }
        }
        // Another song of the setlist shows its own settings.
        .task(id: player.root) {
            gapSeconds = player.item?.practice?.gap.seconds ?? 0
            gapCountIn = player.item?.practice?.gap.countIn ?? player.session.countIn
        }
    }

    func content(_ list: Playlist) -> some View {
        let missing = library.missing
        return List {
            Section {
                ForEach(Array(list.items.enumerated()), id: \.element.root) { index, item in
                    let current = item.root == player.root
                    let gone = missing.contains(item.root)
                    Button {
                        player.open(item, autoplay: player.session.playing || player.waitUntil != nil)
                    } label: {
                        PlaylistItemRow(index: index, item: item, title: library.title(item), duration: library.duration(item), missing: gone, next: !current && item.root == player.step(1)?.root)
                    }
                    .disabled(gone || current)
                    .listRowBackground(current ? Color.accentColor.opacity(0.12) : nil)
                    .accessibilityAddTraits(current ? .isSelected : [])
                }
            } header: {
                RemainingTime(player: player, list: list, missing: missing)
            }
            Section {
                Toggle("最後の曲の後、最初から繰り返す", isOn: $player.loopsPlaylist)
                Toggle("音量を揃える", isOn: Binding(get: { list.normalize }, set: { player.setEvenLoudness($0) }))
            } footer: {
                Text("音量を揃えると、各曲の大きさを測って同じくらいの音量で再生します。曲ごとの音量はそのまま掛かります。")
            }
            if player.item != nil {
                Section {
                    Stepper("曲間：\(gapSeconds)秒", value: $gapSeconds, in: 0...PracticeGap.maxSeconds)
                    Toggle("カウントイン", isOn: $gapCountIn)
                    Button("この曲の設定を保存") {
                        player.savePractice(PracticeGap(seconds: gapSeconds, countIn: gapCountIn))
                    }
                    if player.item?.practice != nil {
                        Button("保存した設定を消す", role: .destructive) { player.clearPractice() }
                    }
                } header: {
                    Text("この曲の設定")
                } footer: {
                    Text(player.item?.practice.map { "保存済み：\(Practice.summary($0))" }
                        ?? "今のミキサー（ミュート・ソロ・音量）と、この曲の前に空ける時間・カウントインを、このプレイリストのこの曲に保存します。プレイリストから再生すると、この設定で始まります。")
                }
            }
        }
        .navigationTitle(list.name)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .confirmationAction) { Button("閉じる") { dismiss() } } }
    }
}

/// "残り 12:34" from the playhead to the end of the setlist, without missing songs.
struct RemainingTime: View {
    let player: SongPlayer
    @Environment(LibraryModel.self) private var library
    let list: Playlist
    let missing: Set<String>

    var body: some View {
        let index = list.items.firstIndex { $0.root == player.root } ?? list.items.count
        let later = list.items.dropFirst(index + 1).filter { !missing.contains($0.root) }.reduce(0) { $0 + library.duration($1) }
        let left = max(0, player.session.project.durationSec - player.session.currentTime)
        Text("残り \(Theory.timeLabel(Double(Int(left.rounded(.up))) + later))")
            .monospacedDigit()
    }
}

/// One song of a playlist: its number, title, length and the settings saved for it.
struct PlaylistItemRow: View {
    let index: Int
    let item: PlaylistItem
    let title: String
    let duration: Double
    let missing: Bool
    var next = false

    var body: some View {
        HStack(spacing: 12) {
            Text("\(index + 1)").monospacedDigit().foregroundStyle(.secondary).frame(minWidth: 20)
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(title).foregroundStyle(missing ? .secondary : .primary).lineLimit(2)
                    if next { Text("次").font(.caption2.bold()).foregroundStyle(.tint) }
                }
                if missing {
                    Text("見つかりません").font(.caption).foregroundStyle(.orange)
                } else if let practice = item.practice {
                    Text(Practice.summary(practice)).font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer()
            Text(missing ? "—" : Theory.timeLabel(duration)).monospacedDigit().foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
    }
}
