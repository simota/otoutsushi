import Foundation

/// Chord, key and tuning names as the desktop app writes them (src/types.ts, otoutsushi/text.py).
public enum Theory {
    static let sharps = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"]
    // Players name detuned strings with flats (E♭ tuning, D♭ tuning).
    static let flats = ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "B"]
    // Without a key signature, use the spellings guitar charts favour.
    static let mixed = ["C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B"]
    static let degrees = ["I", "♭II", "II", "♭III", "III", "IV", "♯IV", "V", "♭VI", "VI", "♭VII", "VII"]
    static let majorKeys = ["C♭", "G♭", "D♭", "A♭", "E♭", "B♭", "F", "C", "G", "D", "A", "E", "B", "F♯", "C♯"]
    static let minorKeys = ["A♭m", "E♭m", "B♭m", "Fm", "Cm", "Gm", "Dm", "Am", "Em", "Bm", "F♯m", "C♯m", "G♯m", "D♯m", "A♯m"]

    /// Floor modulo, as Python's `%`: always 0 to n−1.
    @inlinable public static func mod(_ a: Int, _ n: Int) -> Int { ((a % n) + n) % n }

    public static func pitchName(_ pitch: Int, flats useFlats: Bool = false) -> String {
        (useFlats ? flats : sharps)[mod(pitch, 12)] + String(Int((Double(pitch) / 12).rounded(.down)) - 1)
    }

    public static func rootName(_ root: Int, keyFifths: Int) -> String {
        (keyFifths < 0 ? flats : keyFifths > 0 ? sharps : mixed)[mod(root, 12)]
    }

    /// The chord as written. With `offset` it names the shape played on a detuned or
    /// capoed instrument, spelled without the song's key signature.
    public static func chordName(_ c: Chord, keyFifths: Int, offset: Int = 0) -> String {
        rootName(mod(c.root - offset, 12), keyFifths: offset != 0 ? 0 : keyFifths) + c.quality.rawValue
    }

    /// The chord as a degree of the key signature's major key: in C or A minor, Am is VIm.
    public static func degreeName(_ c: Chord, keyFifths: Int) -> String {
        degrees[mod(c.root - keyFifths * 7, 12)] + c.quality.rawValue
    }

    /// Which chord degree I names, e.g. "I = G" for one sharp.
    public static func degreeKeyLabel(_ keyFifths: Int) -> String {
        "I = " + rootName(mod(keyFifths * 7, 12), keyFifths: keyFifths)
    }

    /// A key signature as players read it: its accidentals and the two keys that use it.
    public static func keySignatureLabel(_ fifths: Int) -> String {
        let accidentals = fifths == 0 ? "なし" : fifths > 0 ? "♯\(fifths)" : "♭\(-fifths)"
        let i = max(0, min(14, fifths + 7))
        return "\(accidentals)（\(majorKeys[i]) / \(minorKeys[i])）"
    }

    /// The key signature `semitones` higher, with at most 5 flats or 6 sharps (text.py).
    public static func transposedFifths(_ fifths: Int, _ semitones: Int) -> Int {
        mod(fifths + 7 * semitones + 5, 12) - 5
    }

    /// Standard open-string pitches for a string count, high string first.
    public static func standardTuning(_ instrument: Instrument, strings: Int) -> [Int] {
        switch instrument {
        case .guitar: return [64, 59, 55, 50, 45, 40]
        case .bass: return Array([43, 38, 33, 28, 23].prefix(strings))
        case .drums, .vocals: return []
        }
    }

    public static func tuningPresets(_ instrument: Instrument, strings: Int) -> [(label: String, pitches: [Int])] {
        let std = standardTuning(instrument, strings: strings)
        guard !std.isEmpty else { return [] }
        let shift = { (n: Int) in std.map { $0 - n } }
        let drop = { (base: [Int], label: String) -> (String, [Int]) in
            (label, Array(base.dropLast()) + [base[base.count - 1] - 2])
        }
        return [
            ("レギュラー（E）", std), ("半音下げ（E♭）", shift(1)), ("全音下げ（D）", shift(2)),
            ("1音半下げ（D♭）", shift(3)),
            drop(std, strings == 5 ? "ドロップA" : "ドロップD"),
            drop(shift(2), strings == 5 ? "ドロップG" : "ドロップC"),
        ]
    }

    public static func tuningLabel(_ track: Track) -> String {
        let preset = tuningPresets(track.instrument, strings: track.tuning.count).first { $0.pitches == track.tuning }
        return (preset?.label ?? "カスタムチューニング") + (track.capo > 0 ? "・カポ\(track.capo)" : "")
    }

    /// Semitones between sounding chords and the shapes played: detuned strings plus capo.
    public static func shapeOffset(_ track: Track) -> Int {
        guard track.instrument.isFretted, let first = track.tuning.first else { return 0 }
        let std = standardTuning(track.instrument, strings: track.tuning.count)
        return first - std[0] + track.capo
    }

    /// Whether every string is shifted alike from standard, so standard shapes apply.
    public static func evenlyTuned(_ track: Track) -> Bool {
        let std = standardTuning(track.instrument, strings: track.tuning.count)
        guard std.count == track.tuning.count, let first = track.tuning.first else { return false }
        return zip(track.tuning, std).allSatisfy { $0 - $1 == first - std[0] }
    }

    /// Note name as `notation.spelling(pitch, flats: true)` gives its letter and alteration.
    static func spellingFlats(_ midi: Int) -> (step: String, alter: Int) {
        let names: [(String, Int)] = [("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0),
                                       ("G", -1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0)]
        return names[mod(midi, 12)]
    }

    /// Root letter and alteration for a pitch class in a key (chords.root_spelling).
    static func rootSpelling(_ root: Int, keyFifths: Int) -> (step: String, alter: Int) {
        let sharpsSp: [(String, Int)] = [("C", 0), ("C", 1), ("D", 0), ("D", 1), ("E", 0), ("F", 0),
                                          ("F", 1), ("G", 0), ("G", 1), ("A", 0), ("A", 1), ("B", 0)]
        let flatsSp: [(String, Int)] = [("C", 0), ("D", -1), ("D", 0), ("E", -1), ("E", 0), ("F", 0),
                                         ("G", -1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0)]
        let mixedSp: [(String, Int)] = [("C", 0), ("C", 1), ("D", 0), ("E", -1), ("E", 0), ("F", 0),
                                         ("F", 1), ("G", 0), ("A", -1), ("A", 0), ("B", -1), ("B", 0)]
        return (keyFifths < 0 ? flatsSp : keyFifths > 0 ? sharpsSp : mixedSp)[mod(root, 12)]
    }

    public static func timeLabel(_ sec: Double) -> String {
        let s = max(0, sec)
        return "\(Int(s / 60)):" + String(format: "%02d", Int(s.truncatingRemainder(dividingBy: 60)))
    }
}

extension Project {
    /// The chord sounding in the playback key: `semitones` higher, as the player names it.
    public func keyed(_ chord: Chord, semitones: Int) -> Chord {
        var c = chord
        c.root = Theory.mod(chord.root + semitones, 12)
        return c
    }
}
