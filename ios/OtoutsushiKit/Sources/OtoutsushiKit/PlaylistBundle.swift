import Foundation

/// A playlist with its songs, as one folder to hand to another phone:
///
///     <playlist name>/
///       playlist.json       {"format": "otoutsushi.playlist", "version": 1, "name", "items",
///                            "normalize" (only when on: plays the songs at an even loudness)}
///       songs/<folder>/     each song as the library keeps it (project.json, audio, parts)
///
/// Items are as in the playlists file, with `root` naming the song's folder under `songs/`.
/// Importing copies each song into the library the way a song folder is imported (a song
/// already there with the same project ID is updated), then adds the playlist.
public enum PlaylistBundle {
    public static let format = "otoutsushi.playlist"
    static let formatBeforeRename = "audio2tab.playlist"
    public static let version = 1
    public static let fileName = "playlist.json"
    public static let songsFolder = "songs"

    public enum BundleError: Error, Equatable, LocalizedError {
        case notABundle, newerVersion, empty
        public var errorDescription: String? {
            switch self {
            case .notABundle: return "選んだフォルダは書き出したプレイリストではありません（playlist.json がありません）"
            case .newerVersion: return "新しいバージョンのアプリで書き出したプレイリストです。アプリを更新してください"
            case .empty: return "書き出せる曲がありません"
            }
        }
    }

    struct File: Encodable {
        var format = PlaylistBundle.format
        var version = PlaylistBundle.version
        var name: String
        var items: [PlaylistItem]
        var normalize: Bool?
    }

    /// Writes `list` with every song that can be opened into a new folder under `parent`,
    /// named after the list. Returns the folder and the titles of the songs left out.
    public static func export(_ list: Playlist, from library: Library, to parent: URL) throws -> (folder: URL, skipped: [String]) {
        let fm = FileManager.default
        var items: [PlaylistItem] = []
        var skipped: [String] = []
        var sources: [(PlaylistItem, URL, Project)] = []
        for item in list.items {
            let root = library.folder.appendingPathComponent(item.root)
            guard safeName(item.root), let project = try? ProjectFile.load(root),
                  Library.requiredFiles(project).allSatisfy({ (try? ProjectFile.asset(root, $0)).map { fm.fileExists(atPath: $0.path) } ?? false })
            else { skipped.append(item.title); continue }
            sources.append((item, root, project))
        }
        guard !sources.isEmpty else { throw BundleError.empty }
        try fm.createDirectory(at: parent, withIntermediateDirectories: true)
        let folder = Library(folder: parent).uniqueFolder(for: list.name)
        do {
            for (item, root, project) in sources {
                let target = folder.appendingPathComponent(songsFolder).appendingPathComponent(item.root)
                for path in Library.requiredFiles(project) {
                    let to = target.appendingPathComponent(path)
                    try fm.createDirectory(at: to.deletingLastPathComponent(), withIntermediateDirectories: true)
                    try fm.copyItem(at: try ProjectFile.asset(root, path), to: to)
                }
                try PlaybackFile.copy(from: root, to: target)
                var copy = item
                copy.title = project.title
                copy.durationSec = project.durationSec
                items.append(copy)
            }
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.sortedKeys, .prettyPrinted]
            try encoder.encode(File(name: list.name, items: items, normalize: list.normalize ? true : nil)).write(to: folder.appendingPathComponent(fileName), options: .atomic)
        } catch {
            try? fm.removeItem(at: folder)
            throw error
        }
        return (folder, skipped)
    }

    /// The name and songs of the bundle at `folder`, and whether it evens their loudness,
    /// read without copying anything.
    public static func read(_ folder: URL) throws -> (name: String, items: [PlaylistItem], normalize: Bool) {
        guard let data = try? Data(contentsOf: folder.appendingPathComponent(fileName)),
              case let .object(file)? = try? JSONDecoder().decode(JSONValue.self, from: data),
              case .string(let written)? = file["format"], [format, formatBeforeRename].contains(written),
              case let .number(version)? = file["version"],
              case let .array(items)? = file["items"] else { throw BundleError.notABundle }
        guard version <= Double(PlaylistBundle.version) else { throw BundleError.newerVersion }
        var name = "読み込んだプレイリスト"
        if case let .string(given)? = file["name"], !given.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            name = String(given.prefix(Playlist.maxNameLength))
        }
        var roots = Set<String>()
        // A damaged song entry costs only itself, as in the playlists file.
        let valid = items.compactMap(PlaylistFile.item).filter { safeName($0.root) && roots.insert($0.root).inserted }
        var normalize = false
        if case .bool(true)? = file["normalize"] { normalize = true }
        return (name, valid, normalize)
    }

    /// Copies the bundle's songs into `library`. Returns the playlist's name, its songs as
    /// they are now named in the library, and why each song left out could not be copied.
    public static func importBundle(_ folder: URL, into library: Library) throws -> (name: String, items: [PlaylistItem], failures: [String], normalize: Bool) {
        let (name, entries, normalize) = try read(folder)
        var items: [PlaylistItem] = []
        var failures: [String] = []
        for entry in entries {
            do {
                let root = try library.importSong(from: folder.appendingPathComponent(songsFolder).appendingPathComponent(entry.root))
                let project = try ProjectFile.load(root)
                var item = entry
                item.root = root.lastPathComponent
                item.title = project.title
                item.durationSec = project.durationSec
                // Two entries can name one song, e.g. one exported twice under two folders.
                if !items.contains(where: { $0.root == item.root }) { items.append(item) }
            } catch {
                failures.append("\(entry.title)：\(error.localizedDescription)")
            }
        }
        return (name, items, failures, normalize)
    }

    /// A single folder name: nothing that could reach outside `songs/`.
    static func safeName(_ name: String) -> Bool {
        !name.isEmpty && name != "." && name != ".." && !name.contains("/") && !name.contains("\\") && !name.hasPrefix(".")
    }
}
