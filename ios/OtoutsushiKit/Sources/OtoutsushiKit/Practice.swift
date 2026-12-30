import Foundation

// The player's arithmetic, ported from src/PlayerView.tsx, src/ChordSheet.tsx,
// src/barRangeModel.ts, src/trainer.ts and src/mixer.ts.

/// A chord with the time it sounds until.
public struct ChordSpan: Equatable, Sendable {
    public var chord: Chord
    public var start: Double
    public var end: Double
}

public struct SectionSpan: Equatable, Sendable, Identifiable {
    public var section: Section
    public var span: TimeSpan
    public var id: String { section.id }
}

/// A range of the recording in seconds.
public struct TimeSpan: Equatable, Sendable {
    public var start: Double
    public var end: Double
    public init(start: Double, end: Double) {
        self.start = start
        self.end = end
    }
    public var length: Double { end - start }
}

public enum Timeline {
    /// Index of the last item starting at or before `t`, or −1.
    public static func currentIndex(_ starts: [Double], _ t: Double) -> Int {
        var low = 0, high = starts.count
        while low < high {
            let mid = (low + high) >> 1
            if starts[mid] <= t { low = mid + 1 } else { high = mid }
        }
        return low - 1
    }

    /// Chords in score order with the time each sounds until.
    public static func chordSpans(_ p: Project) -> [ChordSpan] {
        let chords = p.chords.stableSorted { $0.tick < $1.tick }
        let starts = chords.map { p.seconds(atTick: Double($0.tick)) }
        return chords.indices.map { i in
            ChordSpan(chord: chords[i], start: starts[i], end: i + 1 < chords.count ? starts[i + 1] : p.durationSec)
        }
    }

    /// Bar lines in seconds that fall inside the recording.
    public static func barTimes(_ p: Project) -> [Double] {
        var times: [Double] = []
        var tick = 0
        while true {
            let t = p.seconds(atTick: Double(tick))
            if t >= p.durationSec || times.count > 5000 { break }
            if t >= 0 { times.append(t) }
            tick += p.barTicks
        }
        return times
    }

    /// Beat times inside `span`, with whether each starts a bar: for the metronome.
    public static func beats(_ p: Project, in span: TimeSpan) -> [(sec: Double, downbeat: Bool)] {
        var result: [(Double, Bool)] = []
        let first = max(0, Int((p.ticks(atSeconds: span.start) / Double(p.beatTicks)).rounded(.down)) - 1)
        var beat = first
        while result.count < 20000 {
            let tick = beat * p.beatTicks
            let t = p.seconds(atTick: Double(tick))
            if t >= span.end { break }
            if t >= span.start, t >= 0 { result.append((t, tick % p.barTicks == 0)) }
            beat += 1
        }
        return result
    }

    /// Sections with their end (the next section's start, or the song's end).
    public static func sectionSpans(_ p: Project) -> [SectionSpan] {
        let sections = p.sections.stableSorted { $0.startSec < $1.startSec }
        return sections.indices.map { i in
            SectionSpan(section: sections[i], span: TimeSpan(start: sections[i].startSec, end: i + 1 < sections.count ? sections[i + 1].startSec : p.durationSec))
        }
    }

    public static func sortedLyrics(_ p: Project) -> [LyricLine] {
        p.lyrics.filter { !PyText.strip($0.text).isEmpty }.stableSorted { $0.startSec < $1.startSec }
    }
}

// MARK: - Chord sheet

/// One bar of the chord sheet: its chords (with a held chord named again at the start),
/// the section that starts there and the words sung in it.
public struct SheetBar: Equatable, Sendable, Identifiable {
    public var index: Int
    public var measure: Int
    public var startTick: Int
    public var start: Double
    public var end: Double
    public var chords: [SheetChord]
    public var section: String?
    public var lyrics: String?
    public var analysed: Bool
    public var id: Int { index }
}

public struct SheetChord: Equatable, Sendable, Identifiable {
    public var chord: Chord
    public var name: String
    /// "2拍目" when chords leave the beat grid (tempo changes), else nil.
    public var position: String?
    public var carried: Bool
    public var id: String { chord.id + (carried ? "-held" : "") }
}

/// How chords are named on the sheet and in the player.
public enum ChordNotation: String, CaseIterable, Sendable {
    case sounding, shape, degree

    public var label: String {
        switch self {
        case .sounding: return "実音"
        case .shape: return "押さえ方"
        case .degree: return "度数"
        }
    }
}

public enum ChordSheetModel {
    public static let barsPerRow = 4

    /// Section names and sung words by bar index (ChordSheet.barAnnotations).
    public static func annotations(_ p: Project) -> (sections: [Int: String], lyrics: [Int: String]) {
        let bar = Double(p.barTicks)
        func barOf(_ sec: Double) -> Int { Int(((p.ticks(atSeconds: sec) + 10) / bar).rounded(.down)) }
        var sections: [Int: String] = [:]
        for s in p.sections { sections[barOf(s.startSec)] = s.label }
        var sung: [Int: [String]] = [:]
        var order: [Int] = []
        func add(_ b: Int, _ text: String, _ newLine: Bool) {
            var parts = sung[b] ?? []
            if sung[b] == nil { order.append(b) }
            if newLine || parts.isEmpty { parts.append(text) } else { parts[parts.count - 1] += text }
            sung[b] = parts
        }
        func squeeze(_ s: String) -> String { PyText.string(s.unicodeScalars.filter { !PyText.isSpace($0) }) }
        for line in Timeline.sortedLyrics(p) {
            // Word times apply only while the words still spell the line.
            let useWords = !line.words.isEmpty && squeeze(line.words.map(\.text).joined()) == squeeze(line.text)
            let words: [(Double, String)] = useWords ? line.words.map { ($0.startSec, $0.text) } : [(line.startSec, line.text)]
            var previous: Int?
            for (start, text) in words {
                let b = barOf(start)
                add(b, previous == b ? text : trimStart(text), previous == nil)
                previous = b
            }
        }
        var lyrics: [Int: String] = [:]
        for b in order { lyrics[b] = sung[b]!.map { PyText.strip($0) }.joined(separator: " / ") }
        return (sections, lyrics)
    }

    static func trimStart(_ s: String) -> String {
        let scalars = Array(s.unicodeScalars)
        guard let first = scalars.firstIndex(where: { !PyText.isSpace($0) }) else { return "" }
        return PyText.string(scalars[first...])
    }

    /// Every bar of the song with its chords, named by `name`.
    public static func bars(_ p: Project, name: (Chord) -> String) -> [SheetBar] {
        let beat = p.beatTicks, bar = p.barTicks
        let chords = p.chords.stableSorted { $0.tick < $1.tick }
        let ticks = chords.map(\.tick)
        let showPositions = chords.contains { $0.tick % beat != 0 }
        var last = p.ticks(atSeconds: p.durationSec)
        for t in ticks { last = max(last, Double(t + beat)) }
        let count = min(5000, max(1, Int((last / Double(bar)).rounded(.up))))
        var analysed = p.ticks(atSeconds: p.analysis["range_end_sec"]?.number ?? p.durationSec)
        for t in p.tracks { for n in t.notes { analysed = max(analysed, Double(n.startTick + n.durationTick)) } }
        let (sections, lyrics) = annotations(p)
        var result: [SheetBar] = []
        var cursor = 0
        for index in 0..<count {
            let startTick = max(index * bar, index == 0 ? p.scoreStartTick : 0)
            let endTick = (index + 1) * bar
            // From the bar's start: in a pickup bar, a chord before the pickup's first beat
            // is the held chord below, not one of the bar's own.
            while cursor < chords.count, chords[cursor].tick < startTick { cursor += 1 }
            var items: [SheetChord] = []
            var k = cursor
            while k < chords.count, chords[k].tick < endTick {
                let c = chords[k]
                let position = showPositions ? "\(formatBeat(Double(c.tick % bar) / Double(beat) + 1))拍目" : nil
                items.append(SheetChord(chord: c, name: name(c), position: position, carried: false))
                k += 1
            }
            let isAnalysed = Double(startTick) < analysed
            // The chord held from an earlier bar, named again at this bar's start.
            let heldIndex = TextExport.bisectLeft(ticks, startTick) - 1
            // A chord set before a pickup's first beat has no place of its own: it is
            // written at the score start, as the desktop's sheet and MusicXML do.
            let early = index == 0 && p.pickupTicks > 0
            if isAnalysed || early, items.first?.chord.tick != startTick, heldIndex >= 0 {
                items.insert(SheetChord(chord: chords[heldIndex], name: name(chords[heldIndex]), position: nil, carried: !early), at: 0)
            }
            result.append(SheetBar(
                index: index, measure: index + (p.pickupTicks > 0 ? 0 : 1), startTick: startTick,
                start: max(0, p.seconds(atTick: Double(startTick))), end: min(p.durationSec, p.seconds(atTick: Double(endTick))),
                chords: items, section: sections[index], lyrics: lyrics[index], analysed: isAnalysed))
        }
        return result
    }

    static func formatBeat(_ v: Double) -> String {
        let rounded = (v * 1000).rounded() / 1000
        return rounded == rounded.rounded() ? String(Int(rounded)) : String(rounded)
    }
}

// MARK: - Chord naming in context

/// How the player and chord sheet name chords for a chosen part, notation and key change
/// (App.tsx: chordOffset, playerChordName, sheetOffset, sheetCaption).
public struct ChordNaming: Sendable {
    public var project: Project
    public var track: Track?
    public var notation: ChordNotation
    /// Semitones of the playback key change.
    public var semitones: Int
    /// Whether the chord sheet follows the playback key.
    public var sheetInPlaybackKey: Bool

    public init(project: Project, track: Track?, notation: ChordNotation, semitones: Int = 0, sheetInPlaybackKey: Bool = false) {
        self.project = project
        self.track = track
        self.notation = notation
        self.semitones = semitones
        self.sheetInPlaybackKey = sheetInPlaybackKey
    }

    /// Shapes are named only for fretted parts whose tuning or capo shifts them.
    public var shapeShift: Int { track.map(Theory.shapeOffset) ?? 0 }
    public var chordOffset: Int { notation == .shape ? shapeShift : 0 }
    public var transpose: Int { sheetInPlaybackKey && notation != .degree ? semitones : 0 }
    public var sheetOffset: Int { chordOffset - transpose }

    /// The chord as the player names it, heard after the key change.
    public func playerName(_ c: Chord) -> String {
        if notation == .degree { return Theory.degreeName(c, keyFifths: project.keyFifths) }
        return Theory.chordName(project.keyed(c, semitones: semitones), keyFifths: semitones != 0 ? 0 : project.keyFifths, offset: chordOffset)
    }

    /// The chord as the chord sheet and its exports name it.
    public func sheetName(_ c: Chord) -> String {
        if notation == .degree { return Theory.degreeName(c, keyFifths: project.keyFifths) }
        return Theory.chordName(c, keyFifths: project.keyFifths, offset: sheetOffset)
    }

    /// The chord diagram shown with the player's chord (in the playback key).
    public func playerDiagram(_ c: Chord) -> Voicing? {
        guard notation != .degree, chordOffset == shapeShift else { return nil }
        return Voicings.diagram(for: project.keyed(c, semitones: semitones), track: track, project: project)
    }

    public func sheetDiagram(_ c: Chord) -> Voicing? {
        guard notation != .degree, chordOffset == shapeShift else { return nil }
        return Voicings.diagram(for: transpose != 0 ? project.keyed(c, semitones: semitones) : c, track: track, project: project)
    }

    static func keyShiftLabel(_ n: Int) -> String { "キー\(n > 0 ? "+" : "−")\(abs(n))に移調" }

    /// The line above an exported chord chart saying how its chords are named.
    public var sheetCaption: String {
        if notation == .degree { return "度数で表記（\(Theory.degreeKeyLabel(project.keyFifths))）" }
        if let track, chordOffset != 0 {
            return "\(track.name)：\(Theory.tuningLabel(track))（押さえ方で表記）" + (transpose != 0 ? "・\(ChordNaming.keyShiftLabel(transpose))" : "")
        }
        return transpose != 0 ? "\(ChordNaming.keyShiftLabel(transpose))（実音で表記）" : ""
    }

    public func chordSheetText() -> String {
        TextExport.chordSheet(project, offset: sheetOffset, caption: sheetCaption, degree: notation == .degree)
    }

    /// ChordPro names letters: shapes with the capo when the chart shows shapes.
    public func chordProText() -> String {
        let shapes = notation == .shape
        let fretted = track?.instrument.isFretted ?? false
        let caption = shapes && track != nil && chordOffset != 0 ? "\(track!.name)：\(Theory.tuningLabel(track!))（押さえ方で表記）" : ""
        return TextExport.chordPro(
            project, offset: (shapes ? chordOffset : 0) - transpose,
            capo: shapes && fretted ? track!.capo : 0, caption: caption, transpose: transpose)
    }
}

// MARK: - Bars for loops

public enum BarRange {
    static func measureOf(_ p: Project, _ index: Int) -> Int { index + (p.pickupTicks > 0 ? 0 : 1) }
    static func indexOf(_ p: Project, _ measure: Int) -> Int { measure - (p.pickupTicks > 0 ? 0 : 1) }

    public static func barLines(_ p: Project) -> [(index: Int, sec: Double)] {
        let bar = Double(p.barTicks)
        let last = Int((p.ticks(atSeconds: p.durationSec) / bar - 1e-6).rounded(.up))
        var lines: [(Int, Double)] = []
        var i = 0
        while i < last, i <= 5000 {
            let tick = i == 0 ? Double(p.scoreStartTick) : Double(i) * bar
            let sec = max(0, p.seconds(atTick: tick))
            if sec >= p.durationSec { break }
            if let previous = lines.last, sec <= previous.1 { lines.removeLast() }
            lines.append((i, sec))
            i += 1
        }
        return lines
    }

    static func indexSpan(_ p: Project, _ first: Int, _ last: Int) -> TimeSpan? {
        let lines = barLines(p)
        guard let from = lines.first(where: { $0.index == first }), last >= first else { return nil }
        let to = lines.first { $0.index == last + 1 }
        return TimeSpan(start: from.sec, end: to?.sec ?? p.durationSec)
    }

    public static func measuresSpan(_ p: Project, first: Int, last: Int) -> TimeSpan? {
        indexSpan(p, indexOf(p, first), indexOf(p, last))
    }

    public static func snapToBars(_ p: Project, _ span: TimeSpan) -> TimeSpan? {
        let lines = barLines(p)
        guard !lines.isEmpty else { return nil }
        let marks = lines.map(\.sec) + [p.durationSec]
        func nearest(_ sec: Double) -> Double { marks.reduce(marks[0]) { abs($1 - sec) < abs($0 - sec) ? $1 : $0 } }
        let start = nearest(span.start)
        var end = nearest(span.end)
        if end <= start { end = marks.first { $0 > start } ?? p.durationSec }
        return end > start ? TimeSpan(start: start, end: end) : nil
    }

    public static func spanMeasures(_ p: Project, _ span: TimeSpan) -> (first: Int, last: Int, aligned: Bool)? {
        let lines = barLines(p)
        guard !lines.isEmpty else { return nil }
        let marks = lines.map(\.sec) + [p.durationSec]
        func near(_ sec: Double) -> Bool { marks.contains { abs($0 - sec) <= 0.02 } }
        let first = lines.last { $0.sec <= span.start + 0.02 } ?? lines[0]
        let lastLine = lines.last { $0.sec < span.end - 0.02 }
        let last = lastLine.map { $0.index >= first.index ? $0 : first } ?? first
        return (measureOf(p, first.index), measureOf(p, last.index), near(span.start) && near(span.end))
    }

    public static func shiftSpan(_ p: Project, _ span: TimeSpan, direction: Int) -> TimeSpan? {
        guard let m = spanMeasures(p, span), m.aligned else { return nil }
        let count = m.last - m.first + 1
        let first = m.first + direction * count
        let lines = barLines(p)
        let lowest = measureOf(p, lines[0].index), highest = measureOf(p, lines[lines.count - 1].index)
        if first < lowest || first > highest { return nil }
        return measuresSpan(p, first: first, last: min(highest, first + count - 1))
    }

    public static func measureRange(_ p: Project) -> (first: Int, last: Int)? {
        let lines = barLines(p)
        guard let a = lines.first, let b = lines.last else { return nil }
        return (measureOf(p, a.index), measureOf(p, b.index))
    }

    /// "2〜3小節（0:02〜0:06）", or "2〜3小節の途中" when the span leaves the bar lines.
    public static func label(_ p: Project, _ span: TimeSpan) -> String? {
        guard let m = spanMeasures(p, span) else { return nil }
        let bars = m.first == m.last ? "\(m.first)小節" : "\(m.first)〜\(m.last)小節"
        return m.aligned ? "\(bars)（\(Theory.timeLabel(span.start))〜\(Theory.timeLabel(span.end))）" : "\(bars)の途中"
    }
}

// MARK: - Speed trainer

public struct Trainer: Codable, Equatable, Sendable {
    public static let minRate = 0.5
    public static let maxRate = 1.5
    public static let standard = Trainer(start: 0.7, step: 0.05, every: 2, target: 1)

    public var start: Double
    public var step: Double
    public var every: Int
    public var target: Double

    public init(start: Double, step: Double, every: Int, target: Double) {
        self.start = start
        self.step = step
        self.every = every
        self.target = target
    }

    static func round2(_ v: Double) -> Double { (v * 100).rounded() / 100 }

    /// Within the player's speeds, speeding up towards a target not below its start.
    public var validated: Trainer {
        func clamp(_ v: Double) -> Double { min(Trainer.maxRate, max(Trainer.minRate, v.isFinite ? v : 1)) }
        let s = Trainer.round2(clamp(start))
        return Trainer(
            start: s, step: Trainer.round2(min(0.5, max(0.01, step.isFinite ? step : 0.05))),
            every: min(16, max(1, every)), target: max(s, Trainer.round2(clamp(target))))
    }

    /// Speed after `laps` completed passes.
    public func rate(afterLaps laps: Int) -> Double {
        Trainer.round2(min(target, start + step * Double(laps / every)))
    }

    /// Passes left at the current speed before the next step; nil once at the target.
    public func lapsToNextStep(_ laps: Int) -> Int? {
        rate(afterLaps: laps) >= target ? nil : every - laps % every
    }
}

// MARK: - Mixer

/// What the mixer's sliders and buttons say, by part id or "other" (src/mixer.ts).
public struct MixerState: Equatable, Sendable, Codable {
    public var volumes: [String: Double] = [:]
    public var muted: Set<String> = []
    public var solo: String?
    public init() {}

    public func gain(_ id: String) -> Double {
        if let solo { if solo != id { return 0 } } else if muted.contains(id) { return 0 }
        return volumes[id] ?? 1
    }
}

/// One playback channel: the whole recording when nothing is separated, else each
/// distinct separated stem (shared by parts copied from one another).
public struct MixerChannel: Equatable, Sendable {
    public enum Kind: Equatable, Sendable { case original, stem }
    public var id: String
    public var kind: Kind
    public var name: String
    /// Parts heard through this channel.
    public var trackIDs: [String]
    public var path: String
    public var offsetSec: Double

    /// The frame the stem starts at in the recording. The desktop cuts a stem at, and
    /// subtracts it from, int(stem_offset_sec * rate) (engine.py, mixer.py): truncated,
    /// so the phone's subtractive mix lines up with it to the sample.
    public func offsetFrames(sampleRate: Int) -> Int { Int(offsetSec * Double(sampleRate)) }

    /// The channels of a song (mixer.channel_groups): one per distinct stem and offset.
    public static func channels(_ p: Project) -> [MixerChannel] {
        var result: [MixerChannel] = []
        let parts: [(String, String, String?, Double)] = p.tracks.map { ($0.id, $0.name, $0.stem, $0.stemOffsetSec) }
            + p.extraStems.map { ($0.id, $0.name, $0.stem, $0.stemOffsetSec) }
        for (id, name, stem, offset) in parts {
            guard let stem else { continue }
            if let i = result.firstIndex(where: { $0.path == stem && $0.offsetSec == offset }) {
                result[i].trackIDs.append(id)
            } else {
                result.append(MixerChannel(id: id, kind: .stem, name: name, trackIDs: [id], path: stem, offsetSec: offset))
            }
        }
        return result
    }

    /// Gains for playing the mix without a residual file: the original at the "other"
    /// gain and each stem at its gain minus that, since
    /// other·g₀ + Σ sᵢ·gᵢ = original·g₀ + Σ sᵢ·(gᵢ − g₀) when other = original − Σ sᵢ.
    public static func renderGains(_ channels: [MixerChannel], _ state: MixerState) -> (original: Double, stems: [Double]) {
        if channels.isEmpty { return (1, []) }
        let other = state.gain("other")
        // A shared stem follows its first part that is still heard.
        let stems = channels.map { c in (c.trackIDs.map(state.gain).first { $0 > 0 } ?? 0) - other }
        return (other, stems)
    }
}
