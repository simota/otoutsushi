import OtoutsushiKit
import SwiftUI
import UniformTypeIdentifiers

/// The playlists, then the saved songs, newest first by default: search, sort, filter by
/// part, open, add to a playlist, delete with undo, and import song folders from the
/// desktop or recordings to practise with.
struct LibraryView: View {
    @Environment(LibraryModel.self) private var model
    let open: (Route) -> Void
    @State private var showImporter = false
    /// Kept after the picker closes, so its result is read with the kind that opened it.
    @State private var importKind: ImportKind = .folder
    @State private var showSettings = false
    @State private var pendingDelete: SongSummary?

    enum ImportKind: Identifiable {
        case folder, audio, playlist
        var id: Self { self }
    }

    var body: some View {
        @Bindable var model = model
        List {
            if let busy = model.busy {
                HStack(spacing: 12) {
                    ProgressView()
                    Text(busy).font(.callout)
                }
                .accessibilityElement(children: .combine)
            }
            if model.query.isEmpty, !model.songs.isEmpty || !model.playlists.isEmpty {
                Section("プレイリスト") {
                    ForEach(model.playlists) { list in
                        Button { open(.playlist(list.id)) } label: {
                            LabeledContent {
                                Text("\(list.items.count)曲")
                            } label: {
                                Label(list.name, systemImage: "music.note.list")
                            }
                        }
                        .foregroundStyle(.primary)
                    }
                    Button { newPlaylist() } label: { Label("新しいプレイリスト", systemImage: "plus") }
                        .accessibilityIdentifier("newPlaylist")
                }
            }
            Section {
                ForEach(model.visible) { song in
                    Button {
                        if song.status == .ok { open(.song(song.root)) }
                    } label: {
                        SongRow(song: song)
                    }
                    .disabled(song.status != .ok)
                    .swipeActions {
                        Button(role: .destructive) { pendingDelete = song } label: { Label("削除", systemImage: "trash") }
                    }
                    .contextMenu {
                        if song.status == .ok {
                            Menu {
                                ForEach(model.playlists) { list in
                                    Button(list.name) { model.add(song, to: list.id) }
                                }
                                Button { newPlaylist(with: song) } label: { Label("新しいプレイリスト", systemImage: "plus") }
                            } label: {
                                Label("プレイリストに追加", systemImage: "text.badge.plus")
                            }
                        }
                        Button(role: .destructive) { pendingDelete = song } label: { Label("削除", systemImage: "trash") }
                    }
                }
            } header: {
                if model.query.isEmpty, !model.playlists.isEmpty || !model.songs.isEmpty { Text("曲") }
            }
        }
        .overlay {
            if model.visible.isEmpty, model.busy == nil, !model.loading, model.playlists.isEmpty || !model.query.isEmpty {
                if model.songs.isEmpty {
                    ContentUnavailableView {
                        Label("曲がありません", systemImage: "music.note.list")
                    } description: {
                        Text("デスクトップ版で採譜した曲やプレイリストのフォルダを「ファイル」から取り込むか、録音を取り込んで練習できます。")
                    } actions: {
                        Button("曲のフォルダを取り込む") { pick(.folder) }
                            .buttonStyle(.borderedProminent)
                        Button("音声を取り込む") { pick(.audio) }
                        Button { trySample() } label: {
                            VStack(spacing: 2) {
                                Text("サンプル曲で試す")
                                Text("G–Em–C–D・ギターとベースに分離済み")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .buttonStyle(.bordered)
                        .padding(.top, 8)
                        .accessibilityIdentifier("trySample")
                        .accessibilityHint("サンプル曲を追加して開きます")
                    }
                } else {
                    ContentUnavailableView.search(text: model.query)
                }
            }
        }
        .searchable(text: $model.query, prompt: "曲名で検索")
        .navigationTitle("ライブラリ")
        .toolbar {
            ToolbarItem(placement: .topBarLeading) {
                Button { showSettings = true } label: { Label("設定", systemImage: "gearshape") }
            }
            ToolbarItemGroup(placement: .topBarTrailing) {
                Menu {
                    Picker("並び順", selection: $model.sort) {
                        ForEach(LibrarySort.allCases, id: \.self) { Text($0.label).tag($0) }
                    }
                    Picker("パートで絞り込み", selection: $model.filter) {
                        ForEach(LibraryFilter.allCases, id: \.self) { Text($0.label).tag($0) }
                    }
                } label: {
                    Label("並び順と絞り込み", systemImage: "line.3.horizontal.decrease.circle")
                }
                Menu {
                    Button { pick(.folder) } label: { Label("曲のフォルダを取り込む", systemImage: "folder.badge.plus") }
                    Button { pick(.audio) } label: { Label("音声を取り込む", systemImage: "waveform.badge.plus") }
                    Button { pick(.playlist) } label: { Label("プレイリストを取り込む", systemImage: "music.note.list") }
                } label: {
                    Label("取り込む", systemImage: "plus")
                }
                .disabled(model.busy != nil)
                .accessibilityIdentifier("import")
            }
        }
        .fileImporter(
            isPresented: $showImporter,
            allowedContentTypes: importKind == .audio ? [.audio] : [.folder],
            allowsMultipleSelection: true
        ) { result in
            guard case let .success(urls) = result else { return }
            let kind = importKind
            Task {
                switch kind {
                case .folder: await model.importFolders(urls)
                case .audio: await model.importRecordings(urls)
                case .playlist: await model.importPlaylists(urls)
                }
            }
        }
        .refreshable { await model.refresh() }
        .confirmationDialog(
            "「\(pendingDelete?.title ?? "")」を削除しますか？",
            isPresented: Binding(get: { pendingDelete != nil }, set: { if !$0 { pendingDelete = nil } }),
            titleVisibility: .visible
        ) {
            Button("削除", role: .destructive) {
                if let song = pendingDelete { Task { await model.delete(song) } }
            }
        } message: {
            Text("ごみ箱に移します。直後なら元に戻せます。")
        }
        .safeAreaInset(edge: .bottom) {
            if let notice = model.notice {
                NoticeBar(text: notice, action: model.undoToken == nil ? nil : ("元に戻す", undo)) {
                    model.notice = nil
                }
            }
        }
        .alert("操作を完了できませんでした", isPresented: Binding(get: { model.error != nil }, set: { if !$0 { model.error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(model.error ?? "")
        }
        .sheet(isPresented: $showSettings) { SettingsView() }
    }
}

extension LibraryView {
    func pick(_ kind: ImportKind) {
        importKind = kind
        showImporter = true
    }

    func undo() {
        Task { await model.undoDelete() }
    }

    /// Adds the sample song and opens it, so a first run can practise before any song is copied.
    func trySample() {
        Task { if let root = await model.addSample() { open(.song(root)) } }
    }

    /// Makes a playlist, with `song` in it when given, and opens it to name or fill.
    func newPlaylist(with song: SongSummary? = nil) {
        guard let list = model.createPlaylist(with: song) else { return }
        open(.playlist(list.id))
    }
}

struct SongRow: View {
    let song: SongSummary

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(song.title).font(.headline).foregroundStyle(.primary)
            HStack(spacing: 8) {
                switch song.status {
                case .ok:
                    if let d = song.durationSec { Text(Theory.timeLabel(d)).monospacedDigit() }
                    Text(song.analysed ? partsLabel : "未解析")
                case .newer:
                    Label("新しいバージョンのアプリで開いてください", systemImage: "exclamationmark.triangle")
                case .damaged:
                    Label("曲のデータが破損しています", systemImage: "exclamationmark.triangle")
                }
            }
            .font(.subheadline)
            .foregroundStyle(.secondary)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
        .accessibilityHint(song.status == .ok ? "曲を開きます" : "")
    }

    var partsLabel: String {
        var seen: [Instrument] = []
        for i in song.instruments where !seen.contains(i) { seen.append(i) }
        return seen.map(\.displayName).joined(separator: "・")
    }
}

/// A short message at the bottom of the screen, with an optional action.
struct NoticeBar: View {
    let text: String
    var action: (String, () -> Void)?
    let dismiss: () -> Void

    var body: some View {
        HStack {
            Text(text).font(.callout).lineLimit(3)
            Spacer()
            if let action {
                Button(action.0) { action.1(); dismiss() }.bold()
            }
            Button { dismiss() } label: { Image(systemName: "xmark") }
                .accessibilityLabel("閉じる")
        }
        .padding(12)
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
        .padding(.horizontal)
        .padding(.bottom, 8)
        .task(id: text) {
            try? await Task.sleep(nanoseconds: 8_000_000_000)
            dismiss()
        }
    }
}
