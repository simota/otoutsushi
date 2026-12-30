import Foundation

/// The song data the desktop app saves as `project.json` (otoutsushi/model.py, src/types.ts).
///
/// Field names follow the file exactly. Fields added in later formats are optional in the
/// file and take the desktop's defaults, so formats 1 to 6 all decode. Pitches are sounding
/// MIDI pitches; ticks count 480 per quarter note.
public struct Project: Codable, Equatable, Sendable {
    public static let ppq = 480
    /// The last score position the desktop accepts (model.MAX_SCORE_TICK): twenty minutes
    /// at 300 BPM plus 24 seconds of leading rests.
    public static let maxScoreTick = 2_937_600
    /// The newest format this app reads and the one it writes.
    public static let currentSchema = 6

    public var schemaVersion: Int
    public var id: String
    public var revision: Int
    public var title: String
    public var audio: String
    public var audioHash: String
    public var durationSec: Double
    public var sampleRate: Int
    public var waveform: [Double]
    public var tempoMap: [TempoPoint]
    public var beats: Int
    public var beatType: Int
    public var pickupTicks: Int
    public var firstBeatSec: Double
    public var keyFifths: Int
    public var tracks: [Track]
    public var chords: [Chord]
    public var deletedChords: [Chord]
    public var voicings: [String: Int]
    public var warnings: [String]
    public var analysis: [String: AnalysisValue]
    public var sections: [Section]
    public var lyrics: [LyricLine]
    public var extraStems: [ExtraStem]

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version", id, revision, title, audio
        case audioHash = "audio_hash", durationSec = "duration_sec", sampleRate = "sample_rate"
        case waveform, tempoMap = "tempo_map", beats, beatType = "beat_type"
        case pickupTicks = "pickup_ticks", firstBeatSec = "first_beat_sec", keyFifths = "key_fifths"
        case tracks, chords, deletedChords = "deleted_chords", voicings, warnings, analysis
        case sections, lyrics, extraStems = "extra_stems"
    }

    public init(
        id: String = Identifier.make(), title: String, durationSec: Double,
        waveform: [Double] = [], audioHash: String = "", sampleRate: Int = 44100
    ) {
        schemaVersion = Project.currentSchema
        self.id = id
        revision = 0
        self.title = title
        audio = "audio/original.wav"
        self.audioHash = audioHash
        self.durationSec = durationSec
        self.sampleRate = sampleRate
        self.waveform = waveform
        tempoMap = [TempoPoint(tick: 0, bpm: 120)]
        beats = 4
        beatType = 4
        pickupTicks = 0
        firstBeatSec = 0
        keyFifths = 0
        tracks = []
        chords = []
        deletedChords = []
        voicings = [:]
        warnings = []
        analysis = [:]
        sections = []
        lyrics = []
        extraStems = []
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        schemaVersion = try c.decodeIfPresent(Int.self, forKey: .schemaVersion) ?? 1
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? Identifier.make()
        revision = try c.decodeIfPresent(Int.self, forKey: .revision) ?? 0
        title = try c.decode(String.self, forKey: .title)
        audio = try c.decodeIfPresent(String.self, forKey: .audio) ?? "audio/original.wav"
        audioHash = try c.decodeIfPresent(String.self, forKey: .audioHash) ?? ""
        durationSec = try c.decode(Double.self, forKey: .durationSec)
        sampleRate = try c.decodeIfPresent(Int.self, forKey: .sampleRate) ?? 44100
        waveform = try c.decodeIfPresent([Double].self, forKey: .waveform) ?? []
        tempoMap = try c.decodeIfPresent([TempoPoint].self, forKey: .tempoMap)
            ?? [TempoPoint(tick: 0, bpm: 120)]
        beats = try c.decodeIfPresent(Int.self, forKey: .beats) ?? 4
        beatType = try c.decodeIfPresent(Int.self, forKey: .beatType) ?? 4
        pickupTicks = try c.decodeIfPresent(Int.self, forKey: .pickupTicks) ?? 0
        firstBeatSec = try c.decodeIfPresent(Double.self, forKey: .firstBeatSec) ?? 0
        keyFifths = try c.decodeIfPresent(Int.self, forKey: .keyFifths) ?? 0
        tracks = try c.decodeIfPresent([Track].self, forKey: .tracks) ?? []
        chords = try c.decodeIfPresent([Chord].self, forKey: .chords) ?? []
        deletedChords = try c.decodeIfPresent([Chord].self, forKey: .deletedChords) ?? []
        voicings = try c.decodeIfPresent([String: Int].self, forKey: .voicings) ?? [:]
        warnings = try c.decodeIfPresent([String].self, forKey: .warnings) ?? []
        analysis = try c.decodeIfPresent([String: AnalysisValue].self, forKey: .analysis) ?? [:]
        sections = try c.decodeIfPresent([Section].self, forKey: .sections) ?? []
        lyrics = try c.decodeIfPresent([LyricLine].self, forKey: .lyrics) ?? []
        extraStems = try c.decodeIfPresent([ExtraStem].self, forKey: .extraStems) ?? []
    }

    // MARK: Score positions

    /// Ticks in one bar of the song's meter.
    public var barTicks: Int { beats * Project.ppq * 4 / beatType }
    public var beatTicks: Int { Project.ppq * 4 / beatType }
    /// The first tick the score shows: a pickup's first beat, else 0.
    public var scoreStartTick: Int { pickupTicks > 0 ? barTicks - pickupTicks : 0 }

    /// Seconds in the recording at a score tick (Project.tick_to_sec).
    public func seconds(atTick tick: Double) -> Double {
        var sec = firstBeatSec
        for (i, point) in tempoMap.enumerated() {
            let end = i + 1 < tempoMap.count ? Double(tempoMap[i + 1].tick) : .infinity
            sec += max(0, min(tick, end) - Double(point.tick)) * 60 / (Double(Project.ppq) * point.bpm)
            if tick < end { break }
        }
        return sec
    }

    /// The score tick sounding at a time in the recording (Project.sec_to_tick).
    public func ticks(atSeconds seconds: Double) -> Double {
        var left = max(0, seconds - firstBeatSec)
        for (i, point) in tempoMap.enumerated() {
            let end = i + 1 < tempoMap.count ? Double(tempoMap[i + 1].tick) : .infinity
            let span = (end - Double(point.tick)) * 60 / (Double(Project.ppq) * point.bpm)
            if left < span { return Double(point.tick) + left * Double(Project.ppq) * point.bpm / 60 }
            left -= span
        }
        return 0
    }

    /// BPM in effect at a tick.
    public func bpm(atTick tick: Double) -> Double {
        var bpm = tempoMap.first?.bpm ?? 120
        for point in tempoMap where Double(point.tick) <= tick { bpm = point.bpm }
        return bpm
    }

    /// The bar number the score shows for a tick: bar 0 is a pickup.
    public func measureNumber(atTick tick: Int) -> Int {
        tick / barTicks + (pickupTicks > 0 ? 0 : 1)
    }

    /// Whether the last analysis found this key, as the desktop shows it.
    public var estimatedKey: (fifths: Int, label: String)? {
        guard case let .number(value)? = analysis["key_estimate_fifths"],
              value == value.rounded(), (-7...7).contains(Int(value)),
              case let .string(label)? = analysis["key_estimate"] else { return nil }
        return (Int(value), label)
    }

    /// Parts that have been transcribed (any part at all).
    public var isAnalysed: Bool { !tracks.isEmpty }
}

public struct TempoPoint: Codable, Equatable, Sendable {
    public var tick: Int
    public var bpm: Double
    public init(tick: Int, bpm: Double) {
        self.tick = tick
        self.bpm = bpm
    }
}

public enum Instrument: String, Codable, CaseIterable, Sendable {
    case guitar, bass, drums, vocals

    /// The name the desktop app shows (types.ts INSTRUMENT_NAMES).
    public var displayName: String {
        switch self {
        case .guitar: return "ギター"
        case .bass: return "ベース"
        case .drums: return "ドラム"
        case .vocals: return "ボーカル"
        }
    }

    /// Parts with strings: tuning, capo, TAB and fingering apply.
    public var isFretted: Bool { self == .guitar || self == .bass }
}

public struct Note: Codable, Equatable, Sendable, Identifiable {
    public enum Link: String, Codable, Sendable { case legato, slide }

    public var id: String
    public var pitch: Int
    public var onsetSec: Double
    public var offsetSec: Double
    public var startTick: Int
    public var durationTick: Int
    public var velocity: Int
    public var confidence: Double
    public var string: Int?
    public var fret: Int?
    public var locked: Bool
    public var edited: Bool
    public var warning: String?
    public var pitchCurve: [Double]
    public var originPitch: Int?
    public var originOnsetSec: Double?
    public var link: Link?
    public var bend: Int
    public var vibrato: Bool
    public var palmMute: Bool
    public var dead: Bool

    enum CodingKeys: String, CodingKey {
        case id, pitch, onsetSec = "onset_sec", offsetSec = "offset_sec"
        case startTick = "start_tick", durationTick = "duration_tick", velocity, confidence
        case string, fret, locked, edited, warning, pitchCurve = "pitch_curve"
        case originPitch = "origin_pitch", originOnsetSec = "origin_onset_sec"
        case link, bend, vibrato, palmMute = "palm_mute", dead
    }

    public init(
        id: String = Identifier.make(), pitch: Int, onsetSec: Double, offsetSec: Double,
        startTick: Int, durationTick: Int, string: Int? = nil, fret: Int? = nil
    ) {
        self.id = id
        self.pitch = pitch
        self.onsetSec = onsetSec
        self.offsetSec = offsetSec
        self.startTick = startTick
        self.durationTick = durationTick
        velocity = 85
        confidence = 0.5
        self.string = string
        self.fret = fret
        locked = false
        edited = false
        warning = nil
        pitchCurve = []
        originPitch = pitch
        originOnsetSec = onsetSec
        link = nil
        bend = 0
        vibrato = false
        palmMute = false
        dead = false
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? Identifier.make()
        pitch = try c.decode(Int.self, forKey: .pitch)
        onsetSec = try c.decode(Double.self, forKey: .onsetSec)
        offsetSec = try c.decode(Double.self, forKey: .offsetSec)
        startTick = try c.decode(Int.self, forKey: .startTick)
        durationTick = try c.decode(Int.self, forKey: .durationTick)
        velocity = try c.decodeIfPresent(Int.self, forKey: .velocity) ?? 85
        confidence = try c.decodeIfPresent(Double.self, forKey: .confidence) ?? 0.5
        string = try c.decodeIfPresent(Int.self, forKey: .string)
        fret = try c.decodeIfPresent(Int.self, forKey: .fret)
        locked = try c.decodeIfPresent(Bool.self, forKey: .locked) ?? false
        edited = try c.decodeIfPresent(Bool.self, forKey: .edited) ?? false
        warning = try c.decodeIfPresent(String.self, forKey: .warning)
        pitchCurve = try c.decodeIfPresent([Double].self, forKey: .pitchCurve) ?? []
        originPitch = try c.decodeIfPresent(Int.self, forKey: .originPitch) ?? pitch
        originOnsetSec = try c.decodeIfPresent(Double.self, forKey: .originOnsetSec) ?? onsetSec
        link = try c.decodeIfPresent(Link.self, forKey: .link)
        bend = try c.decodeIfPresent(Int.self, forKey: .bend) ?? 0
        vibrato = try c.decodeIfPresent(Bool.self, forKey: .vibrato) ?? false
        palmMute = try c.decodeIfPresent(Bool.self, forKey: .palmMute) ?? false
        dead = try c.decodeIfPresent(Bool.self, forKey: .dead) ?? false
    }

    public var hasTechnique: Bool { link != nil || bend != 0 || vibrato || palmMute || dead }
}

public struct DeletedNote: Codable, Equatable, Sendable {
    public var pitch: Int
    public var onsetSec: Double
    enum CodingKeys: String, CodingKey { case pitch, onsetSec = "onset_sec" }
}

public struct Track: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var name: String
    public var instrument: Instrument
    public var identification: String
    public var tuning: [Int]
    public var capo: Int
    public var maxFret: Int
    public var notes: [Note]
    public var stem: String?
    public var stemOffsetSec: Double
    public var warnings: [String]
    public var deletedNotes: [DeletedNote]

    enum CodingKeys: String, CodingKey {
        case id, name, instrument, identification, tuning, capo, maxFret = "max_fret", notes, stem
        case stemOffsetSec = "stem_offset_sec", warnings, deletedNotes = "deleted_notes"
    }

    public init(
        id: String = Identifier.make(), name: String, instrument: Instrument,
        tuning: [Int]? = nil, capo: Int = 0, notes: [Note] = [], stem: String? = nil
    ) {
        self.id = id
        self.name = name
        self.instrument = instrument
        identification = "suggested"
        self.tuning = tuning ?? Theory.standardTuning(instrument, strings: instrument == .bass ? 4 : 6)
        self.capo = capo
        maxFret = 24
        self.notes = notes
        self.stem = stem
        stemOffsetSec = 0
        warnings = []
        deletedNotes = []
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? Identifier.make()
        name = try c.decode(String.self, forKey: .name)
        instrument = try c.decode(Instrument.self, forKey: .instrument)
        identification = try c.decodeIfPresent(String.self, forKey: .identification) ?? "suggested"
        tuning = try c.decode([Int].self, forKey: .tuning)
        capo = try c.decodeIfPresent(Int.self, forKey: .capo) ?? 0
        maxFret = try c.decodeIfPresent(Int.self, forKey: .maxFret) ?? 24
        notes = try c.decodeIfPresent([Note].self, forKey: .notes) ?? []
        stem = try c.decodeIfPresent(String.self, forKey: .stem)
        stemOffsetSec = try c.decodeIfPresent(Double.self, forKey: .stemOffsetSec) ?? 0
        warnings = try c.decodeIfPresent([String].self, forKey: .warnings) ?? []
        deletedNotes = try c.decodeIfPresent([DeletedNote].self, forKey: .deletedNotes) ?? []
    }
}

public enum ChordQuality: String, Codable, CaseIterable, Sendable {
    case major = "", minor = "m", seventh = "7", majorSeventh = "maj7", minorSeventh = "m7"
    case sus4, dim
}

public struct Chord: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var tick: Int
    public var onsetSec: Double
    public var root: Int
    public var quality: ChordQuality
    public var edited: Bool

    enum CodingKeys: String, CodingKey { case id, tick, onsetSec = "onset_sec", root, quality, edited }

    public init(id: String = Identifier.make(), tick: Int, onsetSec: Double = 0, root: Int, quality: ChordQuality = .major) {
        self.id = id
        self.tick = tick
        self.onsetSec = onsetSec
        self.root = root
        self.quality = quality
        edited = false
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? Identifier.make()
        tick = try c.decode(Int.self, forKey: .tick)
        onsetSec = try c.decode(Double.self, forKey: .onsetSec)
        root = try c.decode(Int.self, forKey: .root)
        quality = try c.decodeIfPresent(ChordQuality.self, forKey: .quality) ?? .major
        edited = try c.decodeIfPresent(Bool.self, forKey: .edited) ?? false
    }
}

public struct Section: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var startSec: Double
    public var label: String
    public var edited: Bool

    enum CodingKeys: String, CodingKey { case id, startSec = "start_sec", label, edited }

    public init(id: String = Identifier.make(), startSec: Double, label: String) {
        self.id = id
        self.startSec = startSec
        self.label = label
        edited = false
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? Identifier.make()
        startSec = try c.decode(Double.self, forKey: .startSec)
        label = try c.decode(String.self, forKey: .label)
        edited = try c.decodeIfPresent(Bool.self, forKey: .edited) ?? false
    }
}

public struct LyricWord: Codable, Equatable, Sendable {
    public var startSec: Double
    public var endSec: Double
    public var text: String
    enum CodingKeys: String, CodingKey { case startSec = "start_sec", endSec = "end_sec", text }
    public init(startSec: Double, endSec: Double, text: String) {
        self.startSec = startSec
        self.endSec = endSec
        self.text = text
    }
}

public struct LyricLine: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var startSec: Double
    public var endSec: Double
    public var text: String
    public var words: [LyricWord]
    public var edited: Bool

    enum CodingKeys: String, CodingKey { case id, startSec = "start_sec", endSec = "end_sec", text, words, edited }

    public init(id: String = Identifier.make(), startSec: Double, endSec: Double, text: String, words: [LyricWord] = []) {
        self.id = id
        self.startSec = startSec
        self.endSec = endSec
        self.text = text
        self.words = words
        edited = false
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? Identifier.make()
        startSec = try c.decode(Double.self, forKey: .startSec)
        endSec = try c.decode(Double.self, forKey: .endSec)
        text = try c.decode(String.self, forKey: .text)
        words = try c.decodeIfPresent([LyricWord].self, forKey: .words) ?? []
        edited = try c.decodeIfPresent(Bool.self, forKey: .edited) ?? false
    }
}

public struct ExtraStem: Codable, Equatable, Sendable, Identifiable {
    public var id: String
    public var name: String
    public var stem: String
    public var stemOffsetSec: Double
    enum CodingKeys: String, CodingKey { case id, name, stem, stemOffsetSec = "stem_offset_sec" }

    public init(id: String = Identifier.make(), name: String, stem: String, stemOffsetSec: Double = 0) {
        self.id = id
        self.name = name
        self.stem = stem
        self.stemOffsetSec = stemOffsetSec
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decodeIfPresent(String.self, forKey: .id) ?? Identifier.make()
        name = try c.decode(String.self, forKey: .name)
        stem = try c.decode(String.self, forKey: .stem)
        stemOffsetSec = try c.decodeIfPresent(Double.self, forKey: .stemOffsetSec) ?? 0
    }
}

/// A value of the free-form `analysis` record: text or a number.
public enum AnalysisValue: Codable, Equatable, Sendable {
    case string(String)
    case number(Double)

    public init(from decoder: Decoder) throws {
        let c = try decoder.singleValueContainer()
        if let text = try? c.decode(String.self) {
            self = .string(text)
        } else {
            self = .number(try c.decode(Double.self))
        }
    }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.singleValueContainer()
        switch self {
        case let .string(text): try c.encode(text)
        case let .number(value):
            // Whole numbers stay integers, as Python writes them.
            if value == value.rounded(), abs(value) < 1e15 { try c.encode(Int(value)) } else { try c.encode(value) }
        }
    }

    public var number: Double? { if case let .number(v) = self { return v } else { return nil } }
    public var string: String? { if case let .string(v) = self { return v } else { return nil } }
}

/// Identifiers in the desktop's format: 32 lowercase hex digits (uuid4().hex).
public enum Identifier {
    public static func make() -> String {
        UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }
}
