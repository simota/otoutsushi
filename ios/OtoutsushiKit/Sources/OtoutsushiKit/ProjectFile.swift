import Foundation

/// Why a song folder cannot be opened. Messages are the desktop's (storage.py) where it has one.
public enum ProjectError: Error, Equatable, LocalizedError {
    case damaged
    case invalid(String)
    case newerFormat
    case tooLarge
    case outsideFolder
    case missingAudio(String)

    public var errorDescription: String? {
        switch self {
        case .damaged: return "曲のデータが破損しています"
        case let .invalid(reason): return "曲のデータの形式が不正です（\(reason)）"
        case .newerFormat: return "この曲は対応していない形式です。新しいバージョンのアプリで開いてください"
        case .tooLarge: return "曲のデータが大きすぎます"
        case .outsideFolder: return "曲のフォルダ外のファイル参照は使用できません"
        case let .missingAudio(path): return "音声ファイルが見つかりません：\(path)"
        }
    }
}

/// Reading and writing `project.json` with the checks the desktop applies (storage.py).
public enum ProjectFile {
    /// Matches MAX_PROJECT_BYTES in storage.py.
    public static let maxBytes = 50_000_000
    public static let knownVersions = 1...Project.currentSchema

    /// Decodes and validates project data. A newer integer format is reported apart from
    /// damage, as the desktop does, so the user is told to update rather than to recover.
    public static func parse(_ data: Data) throws -> Project {
        guard data.count <= maxBytes else { throw ProjectError.tooLarge }
        struct Probe: Decodable {
            enum Version: Decodable {
                case integer(Int), other
                init(from decoder: Decoder) throws {
                    let c = try decoder.singleValueContainer()
                    if (try? c.decode(Bool.self)) != nil { self = .other; return }
                    self = (try? c.decode(Int.self)).map(Version.integer) ?? .other
                }
            }
            let schema_version: Version?
        }
        let probe: Probe
        do {
            probe = try JSONDecoder().decode(Probe.self, from: data)
        } catch DecodingError.typeMismatch {
            throw ProjectError.invalid("データ全体")
        } catch {
            throw ProjectError.damaged
        }
        switch probe.schema_version {
        case nil: break
        case let .integer(version)?:
            if version > Project.currentSchema { throw ProjectError.newerFormat }
            guard knownVersions.contains(version) else { throw ProjectError.invalid("形式番号") }
        case .other?: throw ProjectError.invalid("形式番号")
        }
        let project: Project
        do {
            project = try JSONDecoder().decode(Project.self, from: data)
        } catch {
            throw ProjectError.invalid("項目の型")
        }
        try validate(project)
        return project
    }

    /// The constraints of otoutsushi/model.py that playback, display and exports rely on.
    public static func validate(_ p: Project) throws {
        func check(_ ok: Bool, _ reason: String) throws { if !ok { throw ProjectError.invalid(reason) } }
        // Score positions as model.py bounds them, so no sum of two can overflow.
        func onGrid(_ tick: Int) -> Bool { (0...Project.maxScoreTick).contains(tick) && tick % 20 == 0 }
        // pydantic's max_length counts code points, not Characters.
        try check(PyText.count(p.title) <= 200, "曲名")
        try check(p.durationSec > 0 && p.durationSec <= 1200 && p.durationSec.isFinite, "曲の長さ")
        try check((1...12).contains(p.beats) && [4, 8].contains(p.beatType), "拍子")
        try check((-7...7).contains(p.keyFifths), "調号")
        try check(p.firstBeatSec >= -24 && p.firstBeatSec < p.durationSec, "小節頭")
        try check(p.pickupTicks >= 0 && p.pickupTicks % 20 == 0 && p.pickupTicks < p.barTicks, "弱起")
        try check(!p.tempoMap.isEmpty && p.tempoMap[0].tick == 0, "テンポマップ")
        try check(zip(p.tempoMap, p.tempoMap.dropFirst()).allSatisfy { $0.tick < $1.tick }, "テンポマップ")
        try check(p.tempoMap.allSatisfy { (30...300).contains($0.bpm) }, "テンポ")
        try check(p.tracks.count <= 16 && p.extraStems.count <= 8, "パート数")
        let ids = p.tracks.map(\.id) + p.extraStems.map(\.id)
        try check(Set(ids).count == ids.count && !ids.contains { $0.isEmpty || $0 == "original" || $0 == "other" }, "パートID")
        for track in p.tracks {
            switch track.instrument {
            case .guitar: try check(track.tuning.count == 6, "ギターの弦数")
            case .bass: try check([4, 5].contains(track.tuning.count), "ベースの弦数")
            case .drums, .vocals: try check(track.tuning.isEmpty, "チューニング")
            }
            try check(track.tuning.allSatisfy { (0...100).contains($0) }, "チューニング")
            try check((0...12).contains(track.capo) && (12...36).contains(track.maxFret), "カポ")
            for note in track.notes {
                try check((0...127).contains(note.pitch) && note.offsetSec > note.onsetSec, "音符")
                try check(onGrid(note.startTick) && onGrid(note.durationTick) && note.durationTick > 0, "音符の位置")
                try check((note.string == nil) == (note.fret == nil), "弦とフレット")
                if let s = note.string { try check(s >= 1 && s <= max(1, track.tuning.count), "弦") }
            }
        }
        try check(p.tempoMap.allSatisfy { (0...Project.maxScoreTick).contains($0.tick) }, "テンポマップ")
        try check((p.chords + p.deletedChords).allSatisfy { (0...11).contains($0.root) && onGrid($0.tick) }, "コード")
        let starts = p.sections.map(\.startSec)
        try check(starts == starts.sorted() && starts.allSatisfy { $0 < p.durationSec }, "セクション")
        try check(p.lyrics.allSatisfy { $0.endSec >= $0.startSec }, "歌詞")
        for path in [p.audio] + p.tracks.compactMap(\.stem) + p.extraStems.map(\.stem) {
            try check(isInsideFolder(path), "ファイル参照")
        }
    }

    /// A relative path that stays inside the song folder: no absolute path, no `..`.
    public static func isInsideFolder(_ relative: String) -> Bool {
        guard !relative.isEmpty, !relative.hasPrefix("/"), !relative.hasPrefix("~"), !relative.contains("\\") else { return false }
        var depth = 0
        for part in relative.split(separator: "/", omittingEmptySubsequences: true) {
            if part == ".." { depth -= 1 } else if part != "." { depth += 1 }
            if depth < 0 { return false }
        }
        return depth > 0
    }

    /// The file a project path names inside `root`, refusing paths that leave it.
    public static func asset(_ root: URL, _ relative: String) throws -> URL {
        guard isInsideFolder(relative) else { throw ProjectError.outsideFolder }
        let url = root.appendingPathComponent(relative).standardizedFileURL
        let base = root.standardizedFileURL.path
        guard url.path.hasPrefix(base.hasSuffix("/") ? base : base + "/") else { throw ProjectError.outsideFolder }
        // A link inside the folder could still point anywhere on disk.
        let resolved = url.resolvingSymlinksInPath().path
        let resolvedBase = root.resolvingSymlinksInPath().path
        if FileManager.default.fileExists(atPath: url.path) {
            guard resolved.hasPrefix(resolvedBase.hasSuffix("/") ? resolvedBase : resolvedBase + "/") else {
                throw ProjectError.outsideFolder
            }
        }
        return url
    }

    public static func load(_ root: URL) throws -> Project {
        let url = root.appendingPathComponent("project.json")
        let values = try? url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
        guard values?.isRegularFile == true else { throw ProjectError.damaged }
        if let size = values?.fileSize, size > maxBytes { throw ProjectError.tooLarge }
        let data: Data
        do { data = try Data(contentsOf: url) } catch { throw ProjectError.damaged }
        return try parse(data)
    }

    /// The project as the desktop writes it: compact JSON with every field, UTF-8 text.
    public static func encode(_ project: Project) throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys, .withoutEscapingSlashes]
        let data = try encoder.encode(project)
        guard data.count <= maxBytes else { throw ProjectError.tooLarge }
        return data
    }

    /// Writes `project.json` through a temporary file, so a failed write keeps the old one.
    public static func save(_ project: Project, to root: URL) throws {
        try validate(project)
        try encode(project).write(to: root.appendingPathComponent("project.json"), options: .atomic)
    }
}
