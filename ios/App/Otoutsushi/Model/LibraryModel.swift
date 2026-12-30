import OtoutsushiKit
import Foundation
import Observation

/// The song library on the phone: listing, importing song folders and recordings,
/// deleting with undo, and the playlists. Work on files runs off the main thread.
@MainActor
@Observable
final class LibraryModel {
    let library: Library
    private(set) var songs: [SongSummary] = []
    private(set) var loading = false
    /// False until the folder was first read: until then no song counts as missing.
    private(set) var listed = false
    var busy: String?
    var notice: String?
    var error: String?
    /// The last deletion, for "元に戻す".
    private(set) var undoToken: (token: String, title: String)?

    var sort: LibrarySort {
        didSet { UserDefaults.standard.set(sort.rawValue, forKey: "library.sort") }
    }
    var filter: LibraryFilter = .all
    var query = ""

    /// The playlists, in the order they were made. Kept out of Documents, which the
    /// Files app shows, as the desktop keeps its own in the app's storage.
    private(set) var playlists: [Playlist]
    private let playlistsFile: URL

    init(folder: URL? = nil) {
        let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        library = Library(folder: folder ?? documents.appendingPathComponent("Songs"))
        playlistsFile = folder.map { $0.appendingPathExtension("playlists.json") } ?? support.appendingPathComponent("playlists.json")
        playlists = PlaylistFile.load(playlistsFile)
        sort = LibrarySort(rawValue: UserDefaults.standard.string(forKey: "library.sort") ?? "") ?? .newest
    }

    var visible: [SongSummary] { Library.arrange(songs, sort: sort, filter: filter, query: query) }

    func refresh() async {
        loading = true
        let library = library
        let result = await Task.detached { () -> Result<[SongSummary], Error> in
            library.collectImports()
            return Result { try library.songs() }
        }.value
        loading = false
        switch result {
        case let .success(list):
            songs = list
            listed = true
        case let .failure(e): error = "ライブラリを読み込めません：\(e.localizedDescription)"
        }
    }

    /// Song folders chosen in Files: each is copied into the library. A written-out
    /// playlist chosen here is imported as a playlist, with its songs.
    func importFolders(_ urls: [URL]) async {
        let bundles = urls.filter { url in
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            return FileManager.default.fileExists(atPath: url.appendingPathComponent(PlaylistBundle.fileName).path)
        }
        await importPlaylists(bundles)
        await runImports(urls.filter { !bundles.contains($0) }, label: "曲のフォルダ") { library, url in
            try library.importSong(from: url)
        }
    }

    /// Recordings chosen in Files: each becomes an untranscribed song to practise with.
    func importRecordings(_ urls: [URL]) async {
        await runImports(urls, label: "音声") { library, url in
            try library.createSong(title: url.deletingPathExtension().lastPathComponent) { destination in
                try AudioImporter.convert(url, to: destination)
            }
        }
    }

    /// Adds the sample song, once, and returns its folder so it can be opened at once.
    func addSample() async -> URL? {
        busy = "サンプル曲を追加しています…"
        let library = library
        let result = await Task.detached { Result { try SampleSong.write(into: library) } }.value
        busy = nil
        await refresh()
        switch result {
        case let .success(root):
            return root
        case let .failure(e):
            error = "サンプル曲を追加できません：\(e.localizedDescription)"
            return nil
        }
    }

    private func runImports(_ urls: [URL], label: String, _ work: @escaping @Sendable (Library, URL) throws -> URL) async {
        guard !urls.isEmpty else { return }
        undoToken = nil
        var done = 0
        var failures: [String] = []
        for (i, url) in urls.enumerated() {
            busy = urls.count > 1 ? "\(i + 1)/\(urls.count)件目「\(url.lastPathComponent)」を取り込み中…" : "「\(url.lastPathComponent)」を取り込み中…"
            let library = library
            let result = await Task.detached { () -> Result<URL, Error> in
                // Files outside the app's container need their security scope opened.
                let scoped = url.startAccessingSecurityScopedResource()
                defer { if scoped { url.stopAccessingSecurityScopedResource() } }
                return Result { try work(library, url) }
            }.value
            switch result {
            case .success: done += 1
            case let .failure(e): failures.append("\(url.lastPathComponent)：\(e.localizedDescription)")
            }
        }
        busy = nil
        await refresh()
        if failures.isEmpty {
            notice = urls.count > 1 ? "\(urls.count)件の\(label)を取り込みました" : "\(label)を取り込みました"
        } else {
            error = "\(urls.count)件中\(done)件を取り込みました\n" + failures.joined(separator: "\n")
        }
    }

    func delete(_ song: SongSummary) async {
        let library = library
        let result = await Task.detached { Result { try library.trash(song.root) } }.value
        switch result {
        case let .success(token):
            undoToken = (token, song.title)
            notice = "「\(song.title)」を削除しました"
        case let .failure(e): error = "削除できません：\(e.localizedDescription)"
        }
        await refresh()
    }

    func undoDelete() async {
        guard let undo = undoToken else { return }
        undoToken = nil
        let library = library
        let result = await Task.detached { Result { try library.restore(undo.token) } }.value
        if case let .failure(e) = result { error = e.localizedDescription } else { notice = "「\(undo.title)」を元に戻しました" }
        await refresh()
    }

    func emptyTrash() async -> Int {
        undoToken = nil
        let library = library
        return await Task.detached { library.emptyTrash() }.value
    }

    func storage() async -> (songs: Int, trash: Int) {
        let library = library
        return await Task.detached { library.storage() }.value
    }

    // MARK: Playlists

    func song(_ root: String) -> SongSummary? { songs.first { $0.id == root } }

    func folder(_ root: String) -> URL { library.folder.appendingPathComponent(root) }

    /// A playlist song's title and length as the library has them now, else as added.
    func title(_ item: PlaylistItem) -> String { song(item.root)?.title ?? item.title }
    func duration(_ item: PlaylistItem) -> Double { song(item.root)?.durationSec ?? item.durationSec }

    /// Songs of the playlists that cannot be opened: gone from the library, or unreadable.
    var missing: Set<String> {
        guard listed else { return [] }
        let present = Set(songs.filter { $0.status == .ok }.map(\.id))
        return Set(playlists.flatMap(\.items).map(\.root).filter { !present.contains($0) })
    }

    func playlist(_ id: String?) -> Playlist? { playlists.first { $0.id == id } }

    /// Writes the change, and keeps it only when it was written.
    @discardableResult
    private func persist(_ next: [Playlist]) -> Bool {
        do {
            try PlaylistFile.save(next, to: playlistsFile)
            playlists = next
            return true
        } catch {
            self.error = "プレイリストを保存できません：\(error.localizedDescription)"
            return false
        }
    }

    @discardableResult
    func change(_ id: String, _ edit: (inout Playlist) -> Void) -> Bool {
        persist(playlists.map { list in
            guard list.id == id else { return list }
            var list = list
            edit(&list)
            return list
        })
    }

    /// A new empty playlist, named "新しいプレイリスト" (numbered when taken).
    func createPlaylist(with song: SongSummary? = nil) -> Playlist? {
        var list = Playlist(name: Playlist.newName(playlists))
        if let song { list = list.adding(PlaylistItem(song)) }
        return persist(playlists + [list]) ? list : nil
    }

    func rename(_ id: String, to name: String) {
        let name = String(name.trimmingCharacters(in: .whitespacesAndNewlines).prefix(Playlist.maxNameLength))
        guard !name.isEmpty else { return }
        change(id) { $0.name = name }
    }

    func deletePlaylist(_ id: String) {
        persist(playlists.filter { $0.id != id })
    }

    func add(_ song: SongSummary, to id: String) {
        guard let list = playlist(id) else { return }
        undoToken = nil
        if list.item(song.id) != nil {
            notice = "「\(song.title)」は「\(list.name)」に入っています"
        } else if change(id, { $0 = $0.adding(PlaylistItem(song)) }) {
            notice = "「\(list.name)」に追加しました"
        }
    }

    // MARK: Playlists with their songs

    /// Writes the playlist with its songs into a new folder in the app's temporary
    /// storage, for the user to move where they like. Nil when it could not be written.
    func exportPlaylist(_ id: String) async -> URL? {
        guard let list = playlist(id) else { return nil }
        busy = "「\(list.name)」を書き出し中…"
        let parent = FileManager.default.temporaryDirectory.appendingPathComponent("export-\(Identifier.make())")
        let library = library
        let result = await Task.detached { Result { try PlaylistBundle.export(list, from: library, to: parent) } }.value
        busy = nil
        switch result {
        case let .success((folder, skipped)):
            if !skipped.isEmpty { notice = "見つからない\(skipped.count)曲は含めていません" }
            return folder
        case let .failure(e):
            try? FileManager.default.removeItem(at: parent)
            error = "書き出せません：\(e.localizedDescription)"
            return nil
        }
    }

    /// Playlist folders chosen in Files: their songs are copied into the library and each
    /// becomes a playlist, named apart from those already here.
    func importPlaylists(_ urls: [URL]) async {
        guard !urls.isEmpty else { return }
        undoToken = nil
        var added: [String] = []
        var failures: [String] = []
        for url in urls {
            busy = "「\(url.lastPathComponent)」を取り込み中…"
            let library = library
            let result = await Task.detached { () -> Result<(name: String, items: [PlaylistItem], failures: [String], normalize: Bool), Error> in
                let scoped = url.startAccessingSecurityScopedResource()
                defer { if scoped { url.stopAccessingSecurityScopedResource() } }
                return Result { try PlaylistBundle.importBundle(url, into: library) }
            }.value
            switch result {
            case let .success(bundle):
                failures += bundle.failures
                let list = Playlist(name: Playlist.uniqueName(bundle.name, playlists), items: bundle.items, normalize: bundle.normalize)
                if persist(playlists + [list]) { added.append(list.name) }
            case let .failure(e):
                failures.append("\(url.lastPathComponent)：\(e.localizedDescription)")
            }
        }
        busy = nil
        await refresh()
        if failures.isEmpty {
            notice = added.count == 1 ? "「\(added[0])」を取り込みました" : "\(added.count)件のプレイリストを取り込みました"
        } else {
            error = "読み込めなかった曲があります\n" + failures.joined(separator: "\n")
        }
    }
}
