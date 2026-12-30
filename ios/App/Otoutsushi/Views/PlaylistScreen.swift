import OtoutsushiKit
import SwiftUI

/// One playlist: play it from the top, open a song in it, reorder, take songs out with
/// undo, rename, write it out with its songs, and delete (src/PlaylistView.tsx).
struct PlaylistScreen: View {
    let id: String
    let open: (Route) -> Void
    @Environment(LibraryModel.self) private var library
    @Environment(\.dismiss) private var dismiss
    @State private var renaming = false
    @State private var name = ""
    @State private var confirmDelete = false
    /// A song taken out, offered back while its notice is shown.
    @State private var removed: (item: PlaylistItem, index: Int)?
    /// The written folder, in temporary storage until the user moves it.
    @State private var exported: URL?

    var body: some View {
        if let list = library.playlist(id) {
            content(list)
        } else {
            ContentUnavailableView("プレイリストがありません", systemImage: "music.note.list")
        }
    }

    func content(_ list: Playlist) -> some View {
        let missing = library.missing
        let total = list.items.filter { !missing.contains($0.root) }.reduce(0) { $0 + library.duration($1) }
        let first = list.firstPlayable(missing: missing)
        return List {
            if !list.items.isEmpty {
                Section {
                    ForEach(Array(list.items.enumerated()), id: \.element.root) { index, item in
                        let gone = missing.contains(item.root)
                        Button {
                            open(.song(library.folder(item.root), playlist: id, autoplay: false))
                        } label: {
                            PlaylistItemRow(index: index, item: item, title: library.title(item), duration: library.duration(item), missing: gone)
                        }
                        .disabled(gone)
                        .swipeActions {
                            Button(role: .destructive) { remove(item, at: index) } label: { Label("外す", systemImage: "minus.circle") }
                        }
                        .contextMenu {
                            Button(role: .destructive) { remove(item, at: index) } label: { Label("プレイリストから外す", systemImage: "minus.circle") }
                        }
                    }
                    .onMove { from, to in library.change(id) { $0.items.move(fromOffsets: from, toOffset: to) } }
                } header: {
                    HStack {
                        Text("\(list.items.count)曲 · \(Theory.timeLabel(total))").monospacedDigit()
                        Spacer()
                        Button {
                            if let first { open(.song(library.folder(first.root), playlist: id, autoplay: true)) }
                        } label: {
                            Label("再生", systemImage: "play.fill")
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(first == nil)
                        .accessibilityLabel("プレイリストを再生")
                        .accessibilityIdentifier("playPlaylist")
                    }
                    .textCase(nil)
                }
            }
        }
        .overlay {
            if list.items.isEmpty {
                ContentUnavailableView("まだ曲がありません", systemImage: "music.note.list", description: Text("ライブラリの曲を長押しして「プレイリストに追加」を選ぶと追加できます。"))
            }
        }
        .navigationTitle(list.name)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                if !list.items.isEmpty { EditButton() }
                Menu {
                    Button {
                        name = list.name
                        renaming = true
                    } label: { Label("名前を変更", systemImage: "pencil") }
                    Toggle(isOn: Binding(get: { list.normalize }, set: { on in library.change(id) { $0.normalize = on } })) {
                        Label("音量を揃える", systemImage: "speaker.wave.2")
                    }
                    Button {
                        Task { exported = await library.exportPlaylist(id) }
                    } label: { Label("曲ごと書き出す", systemImage: "square.and.arrow.up") }
                        .disabled(first == nil || library.busy != nil)
                    Button(role: .destructive) { confirmDelete = true } label: { Label("プレイリストを削除", systemImage: "trash") }
                } label: {
                    Label("プレイリストの操作", systemImage: "ellipsis.circle")
                }
            }
        }
        .alert("操作を完了できませんでした", isPresented: Binding(get: { library.error != nil }, set: { if !$0 { library.error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(library.error ?? "")
        }
        .alert("プレイリスト名", isPresented: $renaming) {
            TextField("プレイリスト名", text: $name)
            Button("保存") { library.rename(id, to: name) }
                .disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            Button("キャンセル", role: .cancel) {}
        }
        .confirmationDialog("「\(list.name)」を削除しますか？", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("削除", role: .destructive) {
                dismiss()
                library.deletePlaylist(id)
            }
        } message: {
            Text("曲はライブラリに残ります。")
        }
        .fileMover(isPresented: Binding(get: { exported != nil }, set: { if !$0 { discardExport() } }), file: exported) { result in
            if case .success = result { library.notice = "「\(list.name)」を曲ごと書き出しました" }
            discardExport()
        }
        .overlay {
            if let busy = library.busy {
                ProgressView(busy).padding().background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
            }
        }
        .safeAreaInset(edge: .bottom) {
            if let notice = library.notice, removed == nil {
                NoticeBar(text: notice) { library.notice = nil }
            }
            if let removed {
                NoticeBar(text: "「\(library.title(removed.item))」をプレイリストから外しました", action: ("元に戻す", undo)) {
                    self.removed = nil
                }
            }
        }
    }

    /// Removes what is left in temporary storage: everything when the move was cancelled.
    func discardExport() {
        guard let folder = exported else { return }
        exported = nil
        try? FileManager.default.removeItem(at: folder.deletingLastPathComponent())
    }

    func remove(_ item: PlaylistItem, at index: Int) {
        if library.change(id, { $0 = $0.removing(item.root) }) { removed = (item, index) }
    }

    func undo() {
        guard let removed else { return }
        library.change(id) { list in
            guard list.item(removed.item.root) == nil else { return }
            list.items.insert(removed.item, at: min(removed.index, list.items.count))
        }
    }
}
