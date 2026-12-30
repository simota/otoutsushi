import Foundation

/// The song's playback settings, kept beside its data so they travel with the folder
/// (a playlist written out, a song copied to the desktop) without being an edit of the
/// score or a new data format. The desktop reads and writes the same file (storage.py).
public enum PlaybackFile {
    public static let name = "playback.json"

    /// The volume the song plays at: 1 when never set, or when the file is unreadable.
    public static func volume(_ root: URL) -> Double {
        guard case let .number(volume)? = read(root)["volume"], (0...1).contains(volume) else { return 1 }
        return volume
    }

    public static func saveVolume(_ volume: Double, to root: URL) throws {
        try update(root, ["volume": min(max(volume, 0), 1)])
    }

    /// The song's kept loudness measurement, if it has a readable one.
    static func loudness(_ root: URL) -> Loudness.Measurement? {
        guard case let .object(m)? = read(root)["loudness"],
              case let .number(peak)? = m["peak"],
              case let .string(audio)? = m["audio"],
              case let .number(size)? = m["size"] else { return nil }
        let lufs: Double?
        switch m["lufs"] {
        case let .number(value)?: lufs = value
        case .null?: lufs = nil
        default: return nil
        }
        return Loudness.Measurement(lufs: lufs, peak: peak, audio: audio, size: Int(size))
    }

    static func saveLoudness(_ m: Loudness.Measurement, to root: URL) throws {
        try update(root, ["loudness": ["lufs": m.lufs ?? NSNull(), "peak": m.peak, "audio": m.audio, "size": m.size] as [String: Any]])
    }

    /// Copies the song's settings from `source` into `target`, when it has any.
    static func copy(from source: URL, to target: URL) throws {
        let url = try ProjectFile.asset(source, name)
        guard FileManager.default.fileExists(atPath: url.path) else { return }
        try FileManager.default.copyItem(at: url, to: target.appendingPathComponent(name))
    }

    private static func read(_ root: URL) -> [String: JSONValue] {
        guard let url = try? ProjectFile.asset(root, name),
              let data = try? Data(contentsOf: url),
              case let .object(file)? = try? JSONDecoder().decode(JSONValue.self, from: data) else { return [:] }
        return file
    }

    /// Sets some of the settings, keeping the others (those of a newer app among them).
    private static func update(_ root: URL, _ values: [String: Any]) throws {
        var file: [String: Any] = [:]
        if let url = try? ProjectFile.asset(root, name), let data = try? Data(contentsOf: url),
           let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            file = object
        }
        file.merge(values) { $1 }
        let data = try JSONSerialization.data(withJSONObject: file, options: [.sortedKeys])
        try data.write(to: root.appendingPathComponent(name), options: .atomic)
    }
}
