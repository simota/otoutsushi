import Foundation

// Playlists (setlists), ported from src/playlists.ts. The desktop keeps its playlists in
// the web view's storage, so the phone keeps its own in a file of the same shape; a song
// is named by its folder in the library rather than by a desktop path.

/// A song's mixer as saved in a setlist. Keys outlive re-transcription, which renews part
/// ids: an instrument name, `stem:` plus an extra stem's name, or "other".
public struct PracticeMixer: Codable, Equatable, Sendable {
    public var muted: [String]
    public var solo: String?
    public var volumes: [String: Double]

    public init(muted: [String] = [], solo: String? = nil, volumes: [String: Double] = [:]) {
        self.muted = muted
        self.solo = solo
        self.volumes = volumes
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(muted, forKey: .muted)
        // Written as null, as the desktop writes it.
        try c.encode(solo, forKey: .solo)
        try c.encode(volumes, forKey: .volumes)
    }
}

/// The pause before a song that the setlist moves on to by itself, and its count-in.
public struct PracticeGap: Codable, Equatable, Sendable {
    public static let maxSeconds = 10
    public var seconds: Int
    public var countIn: Bool

    public init(seconds: Int = 0, countIn: Bool = false) {
        self.seconds = seconds
        self.countIn = countIn
    }
}

public struct PracticeSettings: Codable, Equatable, Sendable {
    public var mixer: PracticeMixer
    public var gap: PracticeGap

    public init(mixer: PracticeMixer, gap: PracticeGap) {
        self.mixer = mixer
        self.gap = gap
    }
}

public struct PlaylistItem: Codable, Equatable, Sendable, Identifiable {
    /// The song's folder name in the library.
    public var root: String
    public var title: String
    public var durationSec: Double
    public var practice: PracticeSettings?
    public var id: String { root }

    enum CodingKeys: String, CodingKey { case root, title, durationSec = "duration_sec", practice }

    public init(root: String, title: String, durationSec: Double, practice: PracticeSettings? = nil) {
        self.root = root
        self.title = title
        self.durationSec = durationSec
        self.practice = practice
    }

    public init(_ song: SongSummary) {
        self.init(root: song.id, title: song.title, durationSec: song.durationSec ?? 0)
    }
}

public struct Playlist: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var name: String
    public var items: [PlaylistItem]
    /// Plays its songs at an even loudness (音量を揃える).
    public var normalize: Bool

    public init(id: String = Identifier.make(), name: String, items: [PlaylistItem] = [], normalize: Bool = false) {
        self.id = id
        self.name = name
        self.items = items
        self.normalize = normalize
    }

    enum CodingKeys: String, CodingKey { case id, name, items, normalize }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = try c.decode(String.self, forKey: .name)
        items = try c.decode([PlaylistItem].self, forKey: .items)
        normalize = try c.decodeIfPresent(Bool.self, forKey: .normalize) ?? false
    }

    /// As the desktop keeps it (src/playlists.ts): the setting only when it is on.
    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(id, forKey: .id)
        try c.encode(name, forKey: .name)
        try c.encode(items, forKey: .items)
        if normalize { try c.encode(true, forKey: .normalize) }
    }

    /// Adds a song at the end; a song is in a list once.
    public func adding(_ item: PlaylistItem) -> Playlist {
        guard !items.contains(where: { $0.root == item.root }) else { return self }
        var list = self
        list.items.append(item)
        return list
    }

    public func removing(_ root: String) -> Playlist {
        var list = self
        list.items.removeAll { $0.root == root }
        return list
    }

    /// Saves or, with nil, clears the practice settings of one song.
    public func settingPractice(_ root: String, _ practice: PracticeSettings?) -> Playlist {
        var list = self
        for i in list.items.indices where list.items[i].root == root { list.items[i].practice = practice }
        return list
    }

    public func item(_ root: String?) -> PlaylistItem? {
        items.first { $0.root == root }
    }

    /// The next or previous song of the list, passing over songs that cannot be found.
    public func adjacent(_ root: String?, _ direction: Int, missing: Set<String> = []) -> PlaylistItem? {
        guard let index = items.firstIndex(where: { $0.root == root }) else { return nil }
        var i = index + direction
        while items.indices.contains(i) {
            if !missing.contains(items[i].root) { return items[i] }
            i += direction
        }
        return nil
    }

    /// The first song of the list that can be played, from its start or from its end.
    public func firstPlayable(fromEnd: Bool = false, missing: Set<String> = []) -> PlaylistItem? {
        (fromEnd ? items.reversed() : items).first { !missing.contains($0.root) }
    }

    /// The song a setlist plays after (1) or before (-1) the open song `root`: the nearest one
    /// that can be played, or, when the setlist loops, the one at its other end. Nil when the
    /// song is not in the setlist. The song itself when it is the only one to play.
    public func step(_ root: String?, _ direction: Int, loop: Bool, missing: Set<String> = []) -> PlaylistItem? {
        if let next = adjacent(root, direction, missing: missing) { return next }
        guard loop, item(root) != nil else { return nil }
        return firstPlayable(fromEnd: direction != 1, missing: missing)
    }

    /// "新しいプレイリスト", numbered when that name is taken.
    public static func newName(_ lists: [Playlist]) -> String { uniqueName("新しいプレイリスト", lists) }

    /// `base`, numbered when a list has that name.
    public static func uniqueName(_ base: String, _ lists: [Playlist]) -> String {
        let names = Set(lists.map(\.name))
        if !names.contains(base) { return base }
        var n = 2
        while names.contains("\(base) \(n)") { n += 1 }
        return "\(base) \(n)"
    }

    public static let maxNameLength = 80
}

// MARK: - Reading and writing

public enum PlaylistFile {
    /// The lists in `data`. A damaged list, song or setting costs only itself.
    public static func decode(_ data: Data) -> [Playlist] {
        guard case let .array(lists)? = try? JSONDecoder().decode(JSONValue.self, from: data) else { return [] }
        return lists.compactMap { value -> Playlist? in
            guard case let .object(list) = value,
                  case let .string(id)? = list["id"], !id.isEmpty,
                  case let .string(name)? = list["name"], !name.isEmpty,
                  case let .array(items)? = list["items"] else { return nil }
            var roots = Set<String>()
            let valid = items.compactMap(item).filter { roots.insert($0.root).inserted }
            var on = false
            if case .bool(true)? = list["normalize"] { on = true }
            return Playlist(id: id, name: name, items: valid, normalize: on)
        }
    }

    public static func encode(_ lists: [Playlist]) throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        return try encoder.encode(lists)
    }

    public static func load(_ url: URL) -> [Playlist] {
        (try? Data(contentsOf: url)).map(decode) ?? []
    }

    public static func save(_ lists: [Playlist], to url: URL) throws {
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try encode(lists).write(to: url, options: .atomic)
    }

    static func item(_ value: JSONValue) -> PlaylistItem? {
        guard case let .object(item) = value,
              case let .string(root)? = item["root"], !root.isEmpty,
              case let .string(title)? = item["title"],
              case let .number(duration)? = item["duration_sec"], duration.isFinite, duration >= 0 else { return nil }
        return PlaylistItem(root: root, title: title, durationSec: duration, practice: item["practice"].flatMap(practice))
    }

    static func practice(_ value: JSONValue) -> PracticeSettings? {
        guard case let .object(p) = value,
              case let .object(mixer)? = p["mixer"],
              case let .object(gap)? = p["gap"],
              case let .array(muted)? = mixer["muted"],
              case let .object(volumes)? = mixer["volumes"],
              case let .number(seconds)? = gap["seconds"],
              case let .bool(countIn)? = gap["countIn"] else { return nil }
        var keys: [String] = []
        for value in muted {
            guard case let .string(key) = value, validKey(key) else { return nil }
            keys.append(key)
        }
        var solo: String?
        switch mixer["solo"] {
        case .null?: solo = nil
        case let .string(key)? where validKey(key): solo = key
        default: return nil
        }
        var levels: [String: Double] = [:]
        for (key, value) in volumes {
            guard validKey(key), case let .number(v) = value, v >= 0, v <= 1 else { return nil }
            levels[key] = v
        }
        guard seconds.rounded() == seconds, seconds >= 0, seconds <= Double(PracticeGap.maxSeconds) else { return nil }
        return PracticeSettings(
            mixer: PracticeMixer(muted: keys, solo: solo, volumes: levels),
            gap: PracticeGap(seconds: Int(seconds), countIn: countIn))
    }

    static func validKey(_ key: String) -> Bool {
        Instrument(rawValue: key) != nil || key == "other" || (key.hasPrefix("stem:") && key.count > 5)
    }
}

/// Any JSON value, read without trusting its shape.
enum JSONValue: Decodable {
    case null, bool(Bool), number(Double), string(String), array([JSONValue]), object([String: JSONValue])

    init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if c.decodeNil() { self = .null }
        else if let v = try? c.decode(Bool.self) { self = .bool(v) }
        else if let v = try? c.decode(Double.self) { self = .number(v) }
        else if let v = try? c.decode(String.self) { self = .string(v) }
        else if let v = try? c.decode([JSONValue].self) { self = .array(v) }
        else { self = .object(try c.decode([String: JSONValue].self)) }
    }
}

// MARK: - Practice settings and the mixer

public enum Practice {
    static func key(_ id: String, _ tracks: [Track], _ extras: [ExtraStem]) -> String? {
        if id == "other" { return "other" }
        if let t = tracks.first(where: { $0.id == id }) { return t.instrument.rawValue }
        return extras.first { $0.id == id }.map { "stem:\($0.name)" }
    }

    /// The mixer as practice settings; the first part of an instrument speaks for it.
    public static func capture(_ state: MixerState, tracks: [Track], extras: [ExtraStem]) -> PracticeMixer {
        var result = PracticeMixer()
        var seen = Set<String>()
        for id in tracks.map(\.id) + extras.map(\.id) + ["other"] {
            guard let key = key(id, tracks, extras), seen.insert(key).inserted else { continue }
            if state.muted.contains(id) { result.muted.append(key) }
            if let v = state.volumes[id], v != 1 { result.volumes[key] = v }
        }
        result.solo = state.solo.flatMap { key($0, tracks, extras) }
        return result
    }

    /// Practice settings as this song's mixer. Mutes and volumes reach every part of an
    /// instrument; a solo, which names one part, the first. Keys the song lacks are ignored.
    public static func apply(_ mixer: PracticeMixer, tracks: [Track], extras: [ExtraStem]) -> MixerState {
        func ids(_ key: String) -> [String] {
            if key == "other" { return ["other"] }
            if key.hasPrefix("stem:") { return extras.filter { "stem:\($0.name)" == key }.map(\.id) }
            return tracks.filter { $0.instrument.rawValue == key }.map(\.id)
        }
        var state = MixerState()
        state.muted = Set(mixer.muted.flatMap(ids))
        state.solo = mixer.solo.flatMap { ids($0).first }
        for (key, v) in mixer.volumes { for id in ids(key) { state.volumes[id] = v } }
        return state
    }

    static func name(_ key: String) -> String {
        if key == "other" { return "その他" }
        if key.hasPrefix("stem:") { return String(key.dropFirst(5)) }
        return Instrument(rawValue: key)?.displayName ?? key
    }

    /// One line for the setlist screen, e.g. "ボーカル ミュート · 間 3秒 · カウントイン".
    public static func summary(_ p: PracticeSettings) -> String {
        var parts: [String] = []
        if !p.mixer.muted.isEmpty { parts.append("\(p.mixer.muted.map(name).joined(separator: "・")) ミュート") }
        if let solo = p.mixer.solo { parts.append("\(name(solo)) ソロ") }
        if !p.mixer.volumes.isEmpty { parts.append("音量") }
        if p.gap.seconds > 0 { parts.append("間 \(p.gap.seconds)秒") }
        if p.gap.countIn { parts.append("カウントイン") }
        return parts.isEmpty ? "既定の設定" : parts.joined(separator: " · ")
    }
}
