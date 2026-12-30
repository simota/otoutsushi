import Foundation

/// A chord shape: frets from the 6th (low) string to the 1st, −1 for a muted string.
public struct Voicing: Equatable, Sendable {
    public var frets: [Int]
    public var barre: Int?
    public init(frets: [Int], barre: Int?) {
        self.frets = frets
        self.barre = barre
    }
}

/// Standard-tuning guitar shapes, as src/voicings.ts lists them.
public enum Voicings {
    static let open: [String: [Int]] = [
        "0:": [-1, 3, 2, 0, 1, 0], "0:7": [-1, 3, 2, 3, 1, 0], "0:maj7": [-1, 3, 2, 0, 0, 0],
        "2:": [-1, -1, 0, 2, 3, 2], "2:m": [-1, -1, 0, 2, 3, 1], "2:7": [-1, -1, 0, 2, 1, 2],
        "2:maj7": [-1, -1, 0, 2, 2, 2], "2:m7": [-1, -1, 0, 2, 1, 1], "2:sus4": [-1, -1, 0, 2, 3, 3],
        "4:": [0, 2, 2, 1, 0, 0], "4:m": [0, 2, 2, 0, 0, 0], "4:7": [0, 2, 0, 1, 0, 0],
        "4:maj7": [0, 2, 1, 1, 0, 0], "4:m7": [0, 2, 0, 0, 0, 0], "4:sus4": [0, 2, 2, 2, 0, 0],
        "7:": [3, 2, 0, 0, 0, 3], "7:7": [3, 2, 0, 0, 0, 1], "7:maj7": [3, 2, 0, 0, 0, 2],
        "9:": [-1, 0, 2, 2, 2, 0], "9:m": [-1, 0, 2, 2, 1, 0], "9:7": [-1, 0, 2, 0, 2, 0],
        "9:maj7": [-1, 0, 2, 1, 2, 0], "9:m7": [-1, 0, 2, 0, 1, 0], "9:sus4": [-1, 0, 2, 2, 3, 0],
    ]
    static let eForm: [ChordQuality: [Int]] = [
        .major: [0, 2, 2, 1, 0, 0], .minor: [0, 2, 2, 0, 0, 0], .seventh: [0, 2, 0, 1, 0, 0],
        .majorSeventh: [0, -1, 1, 1, 0, -1], .minorSeventh: [0, 2, 0, 0, 0, 0], .sus4: [0, 2, 2, 2, 0, 0],
    ]
    static let aForm: [ChordQuality: [Int]] = [
        .major: [-1, 0, 2, 2, 2, 0], .minor: [-1, 0, 2, 2, 1, 0], .seventh: [-1, 0, 2, 0, 2, 0],
        .majorSeventh: [-1, 0, 2, 1, 2, 0], .minorSeventh: [-1, 0, 2, 0, 1, 0], .sus4: [-1, 0, 2, 2, 3, 0],
        .dim: [-1, 0, 1, 2, 1, -1],
    ]

    static func movable(_ shape: [Int], _ fret: Int, barreForm: Bool) -> Voicing {
        Voicing(frets: shape.map { $0 < 0 ? -1 : $0 + fret }, barre: barreForm ? fret : nil)
    }

    /// Shapes for a chord, easiest (open, then lowest) first.
    public static func voicings(root: Int, quality: ChordQuality) -> [Voicing] {
        var result: [Voicing] = []
        if let shape = open["\(root):\(quality.rawValue)"] { result.append(Voicing(frets: shape, barre: nil)) }
        let eFret = Theory.mod(root - 4, 12) == 0 ? 12 : Theory.mod(root - 4, 12)
        let aFret = Theory.mod(root - 9, 12) == 0 ? 12 : Theory.mod(root - 9, 12)
        var forms: [(Int, Voicing)] = []
        // maj7 and dim forms skip strings, so no index-finger barre.
        if let e = eForm[quality] { forms.append((eFret, movable(e, eFret, barreForm: quality != .majorSeventh))) }
        forms.append((aFret, movable(aForm[quality]!, aFret, barreForm: ![.majorSeventh, .dim].contains(quality))))
        // A stable sort, as Array.prototype.sort is.
        for (_, v) in forms.enumerated().sorted(by: { $0.element.0 != $1.element.0 ? $0.element.0 < $1.element.0 : $0.offset < $1.offset }).map(\.element) {
            result.append(v)
        }
        return result
    }

    public static func hasOpenShape(root: Int, quality: ChordQuality) -> Bool {
        open["\(Theory.mod(root, 12)):\(quality.rawValue)"] != nil
    }

    /// The diagram the desktop shows for a chord on a guitar part: the shape played
    /// (detune and capo removed), at the index the song saved for that shape name.
    /// Nil when the part is not an evenly tuned guitar.
    public static func diagram(for chord: Chord, track: Track?, project: Project) -> Voicing? {
        guard let track, track.instrument == .guitar, Theory.evenlyTuned(track) else { return nil }
        let shift = Theory.shapeOffset(track)
        let root = Theory.mod(chord.root - shift, 12)
        let list = voicings(root: root, quality: chord.quality)
        let key = Theory.chordName(chord, keyFifths: 0, offset: shift)
        return list[Theory.mod(project.voicings[key] ?? 0, list.count)]
    }
}

/// How the song's chords fall under the fingers for each capo position (src/capo.ts).
public struct CapoOption: Equatable, Sendable {
    public var capo: Int
    public var open: Double
    public var shapes: [String]
    public var hard: [String]
    public var unplayable: Int
}

public enum Capo {
    public static let maxSuggested = 7

    public static func options(_ p: Project, track: Track) -> [CapoOption]? {
        guard track.instrument == .guitar, !p.chords.isEmpty else { return nil }
        let std = Theory.standardTuning(.guitar, strings: track.tuning.count)
        let detune = track.tuning[0] - std[0]
        guard zip(track.tuning, std).allSatisfy({ $0 - $1 == detune }) else { return nil }
        let chords = p.chords.enumerated().sorted { $0.element.tick != $1.element.tick ? $0.element.tick < $1.element.tick : $0.offset < $1.offset }.map(\.element)
        let end = max(p.ticks(atSeconds: p.durationSec), chords.map { Double($0.tick + 480) }.max() ?? 0)
        let weights = chords.indices.map { i in
            max(1, (i + 1 < chords.count ? Double(chords[i + 1].tick) : end) - Double(chords[i].tick))
        }
        let total = weights.reduce(0, +)
        var options: [CapoOption] = []
        for capo in 0...maxSuggested {
            let shift = detune + capo
            var open = 0.0
            var heard: [(String, Double)] = []
            var hard: [String] = []
            for (i, c) in chords.enumerated() {
                let name = Theory.chordName(c, keyFifths: p.keyFifths, offset: shift)
                if let k = heard.firstIndex(where: { $0.0 == name }) { heard[k].1 += weights[i] } else { heard.append((name, weights[i])) }
                if Voicings.hasOpenShape(root: c.root - shift, quality: c.quality) { open += weights[i] } else if !hard.contains(name) { hard.append(name) }
            }
            let unplayable = track.notes.filter { n in
                !track.tuning.contains { pitch in
                    let fret = n.pitch - pitch - capo
                    return fret >= 0 && fret <= track.maxFret - capo
                }
            }.count
            let shapes = heard.enumerated().sorted { $0.element.1 != $1.element.1 ? $0.element.1 > $1.element.1 : $0.offset < $1.offset }.map(\.element.0)
            options.append(CapoOption(capo: capo, open: open / total, shapes: shapes, hard: hard, unplayable: unplayable))
        }
        return options
    }

    public static func suggestions(_ options: [CapoOption], current: Int, limit: Int = 3) -> [CapoOption] {
        let now = options.first { $0.capo == current }
        let base = now?.open ?? 0
        let lost = now?.unplayable ?? 0
        return options.filter { $0.capo != current && $0.open > base + 1e-9 }
            .sorted { a, b in
                let la = a.unplayable > lost ? 1 : 0, lb = b.unplayable > lost ? 1 : 0
                if la != lb { return la < lb }
                if a.open != b.open { return a.open > b.open }
                if a.unplayable != b.unplayable { return a.unplayable < b.unplayable }
                return a.capo < b.capo
            }
            .prefix(limit).map { $0 }
    }
}
