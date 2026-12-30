import Foundation

/// A library row, read without validating the whole score (library.summary).
public struct SongSummary: Equatable, Sendable, Identifiable {
    public enum Status: String, Sendable { case ok, damaged, newer }
    public var root: URL
    public var projectID: String?
    public var title: String
    public var durationSec: Double?
    public var instruments: [Instrument]
    public var modified: Date?
    public var status: Status
    public var id: String { root.lastPathComponent }
    public var analysed: Bool { !instruments.isEmpty }
}

public enum LibrarySort: String, CaseIterable, Sendable {
    case newest, title, length
    public var label: String {
        switch self {
        case .newest: return "新しい順"
        case .title: return "曲名順"
        case .length: return "長さ順"
        }
    }
}

/// "パートで絞り込み": songs with a part, or songs not yet transcribed.
public enum LibraryFilter: Hashable, Sendable {
    case all, instrument(Instrument), unanalysed
    public var label: String {
        switch self {
        case .all: return "すべて"
        case let .instrument(i): return "\(i.displayName)を含む"
        case .unanalysed: return "未解析"
        }
    }
    public static var allCases: [LibraryFilter] { [.all] + Instrument.allCases.map { .instrument($0) } + [.unanalysed] }
}

public enum LibraryError: Error, Equatable, LocalizedError {
    case notASong, missingFile(String), sampleRateMismatch, cannotRestore
    public var errorDescription: String? {
        switch self {
        case .notASong: return "選んだフォルダに曲のデータ（project.json）がありません"
        case let .missingFile(path): return "曲のフォルダに必要なファイルがありません：\(path)"
        case .sampleRateMismatch: return "分離音の形式が原音と一致しません。デスクトップ版で再解析してください"
        case .cannotRestore: return "元に戻せません。ごみ箱から曲が見つかりません"
        }
    }
}

/// The songs saved on the phone: one folder per song in the desktop's layout
/// (`project.json`, `audio/original.wav`, separated parts under `analysis/`), so a folder
/// copied back to the desktop opens there unchanged.
public final class Library: @unchecked Sendable {
    public static let trashName = ".trash"
    public let folder: URL
    let fm = FileManager.default
    /// Tests only: runs after each file an import copies.
    var copyHook: (() throws -> Void)?
    /// Staging and set-aside folders of imports running now, which collectImports keeps.
    private var inUse: Set<String> = []
    private let inUseLock = NSLock()

    /// A folder for an import's own use, kept from collectImports until `release`.
    private func reserve(_ prefix: String) -> URL {
        let name = "\(prefix)\(Identifier.make())"
        inUseLock.withLock { _ = inUse.insert(name) }
        return folder.appendingPathComponent(name)
    }

    private func release(_ url: URL) {
        inUseLock.withLock { _ = inUse.remove(url.lastPathComponent) }
    }

    public init(folder: URL) {
        self.folder = folder
    }

    // MARK: Listing

    public static func summary(of root: URL) -> SongSummary {
        var entry = SongSummary(root: root, projectID: nil, title: root.lastPathComponent, durationSec: nil, instruments: [], modified: nil, status: .damaged)
        let url = root.appendingPathComponent("project.json")
        guard let values = try? url.resourceValues(forKeys: [.isRegularFileKey, .fileSizeKey, .contentModificationDateKey]),
              values.isRegularFile == true, (values.fileSize ?? 0) <= ProjectFile.maxBytes else { return entry }
        entry.modified = values.contentModificationDate
        do {
            let project = try ProjectFile.load(root)
            entry.projectID = project.id
            entry.title = project.title
            entry.durationSec = project.durationSec
            entry.instruments = project.tracks.map(\.instrument)
            entry.status = .ok
        } catch ProjectError.newerFormat {
            entry.status = .newer
        } catch {}
        return entry
    }

    public func songs() throws -> [SongSummary] {
        guard fm.fileExists(atPath: folder.path) else { return [] }
        let children = try fm.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.isDirectoryKey, .isSymbolicLinkKey])
        return children.compactMap { child in
            let values = try? child.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey])
            // Hidden folders include the trash and unfinished imports; links could point anywhere.
            guard !child.lastPathComponent.hasPrefix("."), values?.isSymbolicLink != true, values?.isDirectory == true,
                  fm.fileExists(atPath: child.appendingPathComponent("project.json").path) else { return nil }
            return Library.summary(of: child)
        }
    }

    public static func arrange(_ songs: [SongSummary], sort: LibrarySort, filter: LibraryFilter, query: String) -> [SongSummary] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let matching = songs.filter { s in
            let byQuery = q.isEmpty || s.title.range(of: q, options: [.caseInsensitive, .widthInsensitive]) != nil
            switch filter {
            case .all: return byQuery
            case let .instrument(i): return byQuery && s.instruments.contains(i)
            case .unanalysed: return byQuery && s.status == .ok && s.instruments.isEmpty
            }
        }
        switch sort {
        case .newest: return matching.stableSorted { ($0.modified ?? .distantPast) > ($1.modified ?? .distantPast) }
        case .title: return matching.stableSorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
        case .length: return matching.stableSorted { ($0.durationSec ?? 0) < ($1.durationSec ?? 0) }
        }
    }

    // MARK: Importing a song folder from the desktop

    /// The files a song needs: its data, the original and every separated part it plays.
    public static func requiredFiles(_ p: Project) -> [String] {
        var files = ["project.json", p.audio]
        for path in p.tracks.compactMap(\.stem) + p.extraStems.map(\.stem) where !files.contains(path) { files.append(path) }
        return files
    }

    /// Copies a song folder (as the desktop saves it) into the library. Only the files the
    /// song refers to are copied, not caches or old analyses. A song already in the
    /// library with the same project ID is replaced, so copying a re-edited song again
    /// updates it. Returns the song's folder in the library.
    @discardableResult
    public func importSong(from source: URL) throws -> URL {
        let project: Project
        do {
            project = try ProjectFile.load(source)
        } catch ProjectError.damaged where !fm.fileExists(atPath: source.appendingPathComponent("project.json").path) {
            throw LibraryError.notASong
        }
        let files = Library.requiredFiles(project)
        for path in files {
            let url = try ProjectFile.asset(source, path)
            guard fm.fileExists(atPath: url.path) else { throw LibraryError.missingFile(path) }
        }
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        let staging = reserve(".importing-")
        defer { release(staging) }
        try fm.createDirectory(at: staging, withIntermediateDirectories: false)
        do {
            for path in files {
                let target = staging.appendingPathComponent(path)
                try fm.createDirectory(at: target.deletingLastPathComponent(), withIntermediateDirectories: true)
                try fm.copyItem(at: try ProjectFile.asset(source, path), to: target)
                try copyHook?()
            }
            try PlaybackFile.copy(from: source, to: staging)
            // Only a complete copy may replace a song: a folder removed part way through
            // would otherwise be re-created by the copies after it, without the rest.
            for path in files where !fm.fileExists(atPath: staging.appendingPathComponent(path).path) {
                throw LibraryError.missingFile(path)
            }
            guard try ProjectFile.load(staging).id == project.id else { throw LibraryError.notASong }
            let existing = try songs().first { $0.projectID == project.id }
            let destination = existing?.root ?? uniqueFolder(for: project.title)
            if fm.fileExists(atPath: destination.path) {
                // A copy without a volume of its own keeps the one set on this phone.
                if !fm.fileExists(atPath: staging.appendingPathComponent(PlaybackFile.name).path) {
                    try? PlaybackFile.copy(from: destination, to: staging)
                }
                // The old copy steps aside until the new one is in place.
                let old = reserve(".replacing-")
                defer { release(old) }
                try fm.moveItem(at: destination, to: old)
                do {
                    try fm.moveItem(at: staging, to: destination)
                } catch {
                    try? fm.moveItem(at: old, to: destination)
                    throw error
                }
                try? fm.removeItem(at: old)
            } else {
                try fm.moveItem(at: staging, to: destination)
            }
            return destination
        } catch {
            try? fm.removeItem(at: staging)
            throw error
        }
    }

    /// A folder name for a new song: its title made safe for a file name.
    func uniqueFolder(for title: String) -> URL {
        let banned = CharacterSet(charactersIn: "/\\:*?\"<>|").union(.controlCharacters).union(.newlines)
        var base = String(title.unicodeScalars.map { banned.contains($0) ? "_" : Character($0) })
            .trimmingCharacters(in: .whitespaces)
        while base.hasPrefix(".") { base.removeFirst() }
        // A file name holds 255 bytes; a decomposed or emoji title can reach that in
        // far fewer Characters. Cut whole Characters, leaving room for " 99".
        while base.utf8.count > 120 { base.removeLast() }
        base = base.trimmingCharacters(in: .whitespaces)
        if base.isEmpty { base = "曲" }
        var candidate = folder.appendingPathComponent(base)
        var n = 2
        while fm.fileExists(atPath: candidate.path) {
            candidate = folder.appendingPathComponent("\(base) \(n)")
            n += 1
        }
        return candidate
    }

    // MARK: A song from an audio file

    /// Creates an untranscribed song whose original the caller writes to the given URL
    /// as 32-bit float WAV (the desktop's `audio/original.wav`). The song opens on the
    /// desktop as a newly imported one, ready to transcribe.
    @discardableResult
    public func createSong(title: String, writeOriginal: (URL) throws -> Void) throws -> URL {
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        let staging = reserve(".importing-")
        defer { release(staging) }
        try fm.createDirectory(at: staging.appendingPathComponent("audio"), withIntermediateDirectories: true)
        do {
            let audio = staging.appendingPathComponent("audio/original.wav")
            try writeOriginal(audio)
            let wav = try WAVFile(url: audio)
            guard wav.duration > 0, wav.duration <= 1200 else { throw ImportError.length }
            let peaks = wav.peaks()
            guard (peaks.max() ?? 0) >= 1e-5 else { throw ImportError.silent }
            let project = Project(
                // The desktop's limit counts code points (model.py, pydantic).
                title: PyText.string(title.unicodeScalars.prefix(200)), durationSec: wav.duration, waveform: peaks,
                audioHash: try SHA256Digest.hex(ofFile: audio), sampleRate: wav.sampleRate)
            try ProjectFile.save(project, to: staging)
            let destination = uniqueFolder(for: project.title)
            try fm.moveItem(at: staging, to: destination)
            return destination
        } catch {
            try? fm.removeItem(at: staging)
            throw error
        }
    }

    public enum ImportError: Error, LocalizedError {
        case length, silent, tooLarge
        public var errorDescription: String? {
            switch self {
            case .length: return "音声の長さは0秒より長く20分以内にしてください"
            case .silent: return "音声が無音です。別のファイルを選択してください"
            case .tooLarge: return "音声ファイルは500MBまでです"
            }
        }
    }

    /// Unfinished imports left by a stopped app. Those running now are kept: a pull to
    /// refresh lists the library during an import.
    public func collectImports() {
        guard let children = try? fm.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil) else { return }
        let running = inUseLock.withLock { inUse }
        for child in children where child.lastPathComponent.hasPrefix(".importing-") || child.lastPathComponent.hasPrefix(".replacing-") {
            if !running.contains(child.lastPathComponent) { try? fm.removeItem(at: child) }
        }
    }

    // MARK: Deleting with undo

    var trash: URL { folder.appendingPathComponent(Library.trashName) }

    /// Moves a song to the trash; the returned token restores it.
    public func trash(_ root: URL) throws -> String {
        try fm.createDirectory(at: trash, withIntermediateDirectories: true)
        let token = "\(Identifier.make())-\(root.lastPathComponent)"
        try fm.moveItem(at: root, to: trash.appendingPathComponent(token))
        return token
    }

    public func restore(_ token: String) throws -> URL {
        guard !token.contains("/"), !token.hasPrefix(".") else { throw LibraryError.cannotRestore }
        let source = trash.appendingPathComponent(token)
        guard fm.fileExists(atPath: source.path) else { throw LibraryError.cannotRestore }
        let name = String(token.drop { $0 != "-" }.dropFirst())
        var destination = folder.appendingPathComponent(name.isEmpty ? token : name)
        if fm.fileExists(atPath: destination.path) { destination = uniqueFolder(for: name) }
        try fm.moveItem(at: source, to: destination)
        return destination
    }

    /// Removes the trash for good; returns the bytes freed.
    @discardableResult
    public func emptyTrash() -> Int {
        let size = Library.folderSize(trash)
        try? fm.removeItem(at: trash)
        return size
    }

    public static func folderSize(_ url: URL) -> Int {
        guard let e = FileManager.default.enumerator(at: url, includingPropertiesForKeys: [.fileSizeKey, .isRegularFileKey]) else { return 0 }
        var total = 0
        for case let file as URL in e {
            let v = try? file.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
            if v?.isRegularFile == true { total += v?.fileSize ?? 0 }
        }
        return total
    }

    public func storage() -> (songs: Int, trash: Int) {
        let total = Library.folderSize(folder)
        let trashed = Library.folderSize(trash)
        return (total - trashed, trashed)
    }
}
