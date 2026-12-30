import Foundation

/// A short song made on the device, to try the player before any song is copied from the
/// desktop, and for UI tests: four bars of G–Em–C–D at 120 BPM, a separated guitar and
/// bass, sections, lyrics and a strummed guitar part with its TAB.
public enum SampleSong {
    public static let title = "サンプル曲（G–Em–C–D）"
    /// The project id the sample is saved with, so the app can tell it from the user's songs.
    public static let projectID = "sample0000000000000000000000000000"
    static let rate = 22050
    static let bars = 8

    public static func project(id: String = projectID) -> Project {
        var p = Project(id: id, title: title, durationSec: Double(bars) * 2, sampleRate: rate)
        p.keyFifths = 1
        let progression: [(Int, ChordQuality)] = [(7, .major), (4, .minor), (0, .major), (2, .major)]
        p.chords = (0..<bars).map { b in
            Chord(tick: b * 1920, onsetSec: Double(b) * 2, root: progression[b % 4].0, quality: progression[b % 4].1)
        }
        p.sections = [Section(startSec: 0, label: "Aメロ"), Section(startSec: 8, label: "サビ")]
        p.lyrics = [
            LyricLine(startSec: 2, endSec: 6, text: "ゆっくり 弾いてみよう",
                      words: [LyricWord(startSec: 2, endSec: 3.5, text: "ゆっくり"), LyricWord(startSec: 4, endSec: 6, text: " 弾いてみよう")]),
            LyricLine(startSec: 10, endSec: 14, text: "Play it again"),
        ]
        // Root-position open shapes as (string, fret) from the 6th string up.
        let shapes: [[(Int, Int)]] = [
            [(6, 3), (5, 2), (4, 0), (3, 0), (2, 0), (1, 3)],
            [(6, 0), (5, 2), (4, 2), (3, 0), (2, 0), (1, 0)],
            [(5, 3), (4, 2), (3, 0), (2, 1), (1, 0)],
            [(4, 0), (3, 2), (2, 3), (1, 2)],
        ]
        let tuning = [64, 59, 55, 50, 45, 40]
        var guitar: [Note] = []
        var bass: [Note] = []
        for b in 0..<bars {
            for beat in [0, 2] {
                let tick = b * 1920 + beat * 480
                for (s, f) in shapes[b % 4] {
                    var n = Note(pitch: tuning[s - 1] + f, onsetSec: Double(tick) / 960, offsetSec: Double(tick + 960) / 960,
                                 startTick: tick, durationTick: 960, string: s, fret: f)
                    n.confidence = 0.9
                    guitar.append(n)
                }
            }
            let root = progression[b % 4].0
            let pitch = 28 + Theory.mod(root - 4, 12)
            for beat in 0..<4 {
                let tick = b * 1920 + beat * 480
                bass.append(Note(pitch: pitch, onsetSec: Double(tick) / 960, offsetSec: Double(tick + 400) / 960,
                                 startTick: tick, durationTick: 480))
            }
        }
        var g = Track(id: "guitar", name: "ギター", instrument: .guitar, notes: guitar, stem: "analysis/sample/guitar.wav")
        g.identification = "confirmed"
        let bassTrack = Track(id: "bass", name: "ベース", instrument: .bass, notes: bass, stem: "analysis/sample/bass.wav")
        p.tracks = [g, bassTrack]
        p.analysis = ["key_estimate": .string("Gメジャー"), "key_estimate_fifths": .number(1), "range_end_sec": .number(16)]
        return p
    }

    /// Writes the song's audio: each part synthesised, the original their sum plus a
    /// soft click on every beat (heard as "その他" in the mixer). Returns the song's folder:
    /// the one already in the library when the sample was added before.
    @discardableResult
    public static func write(into library: Library) throws -> URL {
        if let song = try library.songs().first(where: { $0.title == title }) { return song.root }
        let p = project()
        let frames = Int(p.durationSec) * rate
        var guitar = [Float](repeating: 0, count: frames)
        var bass = [Float](repeating: 0, count: frames)
        var other = [Float](repeating: 0, count: frames)
        func add(_ buffer: inout [Float], pitch: Int, from: Double, to: Double, gain: Float, decay: Double) {
            let f = 440 * pow(2, Double(pitch - 69) / 12)
            let a = Int(from * Double(rate)), z = min(frames, Int(to * Double(rate)))
            guard a < z else { return }
            for i in a..<z {
                let t = Double(i - a) / Double(rate)
                buffer[i] += gain * Float(sin(2 * .pi * f * t) * exp(-t * decay))
            }
        }
        for n in p.tracks[0].notes { add(&guitar, pitch: n.pitch, from: n.onsetSec, to: n.offsetSec, gain: 0.06, decay: 2.5) }
        for n in p.tracks[1].notes { add(&bass, pitch: n.pitch, from: n.onsetSec, to: n.offsetSec, gain: 0.3, decay: 3) }
        for beat in 0..<(bars * 4) { add(&other, pitch: 96, from: Double(beat) / 2, to: Double(beat) / 2 + 0.03, gain: 0.15, decay: 80) }
        return try library.createImported(project: p) { root in
            func wav(_ path: String, _ samples: [Float]) throws {
                let url = root.appendingPathComponent(path)
                try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
                let w = try WAVWriter(url: url, sampleRate: rate, channels: 2)
                var interleaved = [Float](repeating: 0, count: samples.count * 2)
                for (i, s) in samples.enumerated() { interleaved[2 * i] = s; interleaved[2 * i + 1] = s }
                try w.write(interleaved: interleaved)
                try w.close()
            }
            try wav("analysis/sample/guitar.wav", guitar)
            try wav("analysis/sample/bass.wav", bass)
            try wav("audio/original.wav", (0..<frames).map { guitar[$0] + bass[$0] + other[$0] })
        }
    }
}

extension Library {
    /// Saves a complete song whose files `write` puts in its folder, and returns the folder.
    func createImported(project: Project, write: (URL) throws -> Void) throws -> URL {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let staging = folder.appendingPathComponent(".importing-\(Identifier.make())")
        try FileManager.default.createDirectory(at: staging, withIntermediateDirectories: true)
        do {
            try write(staging)
            var p = project
            let audio = staging.appendingPathComponent(p.audio)
            p.waveform = try WAVFile(url: audio).peaks()
            p.audioHash = try SHA256Digest.hex(ofFile: audio)
            try ProjectFile.save(p, to: staging)
            let root = uniqueFolder(for: p.title)
            try FileManager.default.moveItem(at: staging, to: root)
            return root
        } catch {
            try? FileManager.default.removeItem(at: staging)
            throw error
        }
    }
}
