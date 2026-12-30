import Foundation

/// The plain-text exports of otoutsushi/text.py, ported line for line: a chord sheet with
/// lyrics, LRC lyrics, ChordPro, ASCII TAB and drum TAB. Each is built from the saved
/// project alone, so a file exported on the phone matches one exported on the desktop.
public enum TextExport {
    static let chartBars = 4
    static let tabWidth = 76
    static let tabGrid = 120

    // MARK: Helpers

    static func bisectLeft<T: Comparable>(_ a: [T], _ x: T) -> Int {
        var lo = 0, hi = a.count
        while lo < hi { let mid = (lo + hi) / 2; if a[mid] < x { lo = mid + 1 } else { hi = mid } }
        return lo
    }

    static func bisectRight<T: Comparable>(_ a: [T], _ x: T) -> Int {
        var lo = 0, hi = a.count
        while lo < hi { let mid = (lo + hi) / 2; if x < a[mid] { hi = mid } else { lo = mid + 1 } }
        return lo
    }

    static func chordName(_ c: Chord, _ keyFifths: Int, _ offset: Int = 0) -> String {
        let sp = Theory.rootSpelling(Theory.mod(c.root - offset, 12), keyFifths: offset != 0 ? 0 : keyFifths)
        return sp.step + (sp.alter > 0 ? "♯" : sp.alter < 0 ? "♭" : "") + c.quality.rawValue
    }

    static func keyName(_ fifths: Int) -> String {
        fifths == 0 ? "調号なし" : fifths > 0 ? "♯\(fifths)" : "♭\(-fifths)"
    }

    static func barOf(_ p: Project, _ seconds: Double) -> Int {
        // A section or line placed on the bar line may sit a hair before it in seconds.
        Int(((p.ticks(atSeconds: seconds) + 10) / Double(p.barTicks)).rounded(.down))
    }

    static func lastBar(_ p: Project, _ chords: [Chord]) -> Int {
        let bar = p.barTicks
        return ([Int((p.ticks(atSeconds: p.durationSec) / Double(bar)).rounded(.up)) - 1] + chords.map { $0.tick / bar }).max()!
    }

    /// (time, character index) anchors of a lyric line, from word timings when they fit.
    static func lineColumns(_ line: LyricLine) -> [(Double, Int)] {
        let text = Array(line.text.unicodeScalars)
        var anchors: [(Double, Int)] = []
        var at = 0
        for word in line.words {
            let part = Array(PyText.strip(word.text).unicodeScalars)
            let found = part.isEmpty ? -1 : PyText.find(text, part, from: at)
            if found < 0 { return [] }
            anchors.append((word.startSec, found))
            at = found + part.count
        }
        return anchors
    }

    /// Character index sung at `seconds` within the line.
    static func column(_ line: LyricLine, _ anchors: [(Double, Int)], _ seconds: Double) -> Int {
        if !anchors.isEmpty {
            var index = 0
            for (start, found) in anchors where start <= seconds + 0.05 { index = found }
            return index
        }
        let span = line.endSec - line.startSec
        let length = PyText.count(line.text)
        if span <= 0 || length == 0 { return 0 }
        let fraction = min(max((seconds - line.startSec) / span, 0.0), 0.999)
        return Int(fraction * Double(length))
    }

    /// Names at their columns; a name never runs into the one before, it moves right.
    static func place(_ placed: [(Int, String)]) -> String {
        var out = ""
        var used = 0
        let sorted = placed.sorted { $0.0 != $1.0 ? $0.0 < $1.0 : PyText.less($0.1, $1.1) }
        for (col, name) in sorted {
            let column = max(col, out.isEmpty ? 0 : used + 1)
            let gap = max(0, column - used)
            out += String(repeating: " ", count: gap) + name
            used += gap + PyText.width(name)
        }
        return out
    }

    static func chordLine(_ text: String, _ placed: [(Int, String)]) -> String {
        let scalars = Array(text.unicodeScalars)
        return place(placed.map { (PyText.width(PyText.slice(scalars, 0, $0.0)), $0.1) })
    }

    static func sortedChords(_ p: Project) -> [Chord] { p.chords.stableSorted { $0.tick < $1.tick } }

    static func sungLines(_ p: Project) -> [LyricLine] {
        p.lyrics.filter { !PyText.strip($0.text).isEmpty }.stableSorted { $0.startSec < $1.startSec }
    }

    struct Span { var label: String; var first: Int; var end: Int; var startSec: Double; var endSec: Double }

    static func spans(_ p: Project, lastBar: Int) -> [Span] {
        let sections = p.sections.stableSorted { $0.startSec < $1.startSec }
        var spans: [Span] = sections.enumerated().map { i, s in
            let following = i + 1 < sections.count ? sections[i + 1] : nil
            return Span(
                label: s.label, first: barOf(p, s.startSec),
                end: following.map { barOf(p, $0.startSec) } ?? lastBar + 1,
                startSec: s.startSec, endSec: following?.startSec ?? p.durationSec + 1)
        }
        if spans.isEmpty || spans[0].first > 0 {
            let firstEnd = spans.first?.first ?? lastBar + 1
            let firstSec = spans.first?.startSec ?? p.durationSec + 1
            spans.insert(Span(label: "", first: 0, end: firstEnd, startSec: 0, endSec: firstSec), at: 0)
        }
        return spans
    }

    /// Bar charts for bars `first..<end`: `| G | Em |` rows of four bars.
    static func chart(_ p: Project, _ chords: [Chord], _ at: [Int], _ first: Int, _ end: Int, pad: Bool, name: (Chord) -> String) -> [String] {
        let bar = p.barTicks
        var cells: [String] = []
        if first < end {
            for b in first..<end {
                let start = max(b * bar, p.scoreStartTick)
                var names = chords[bisectLeft(at, start)..<bisectLeft(at, (b + 1) * bar)].map(name)
                let index = bisectRight(at, start)
                // A chord carried over the bar line is named again at the bar's start.
                if index > 0, chords[index - 1].tick < start { names.insert(name(chords[index - 1]), at: 0) }
                cells.append(names.joined(separator: " "))
            }
        }
        var rows: [String] = []
        var i = 0
        while i < cells.count {
            let row = Array(cells[i..<min(cells.count, i + chartBars)])
            i += chartBars
            if !row.contains(where: { !$0.isEmpty }) { continue }
            rows.append("| " + row.map { pad ? PyText.ljust($0, 6) : $0 }.joined(separator: " | ") + " |")
        }
        return rows
    }

    static func degreeName(_ c: Chord, _ keyFifths: Int) -> String { Theory.degreeName(c, keyFifths: keyFifths) }

    // MARK: Chord sheet

    /// Sections, chords and lyrics: chords over the sung words, bar charts in between.
    public static func chordSheet(_ p: Project, offset: Int = 0, caption: String = "", degree: Bool = false) -> String {
        let chords = sortedChords(p)
        let last = lastBar(p, chords)
        let name: (Chord) -> String = { degree ? degreeName($0, p.keyFifths) : chordName($0, p.keyFifths, offset) }
        let at = chords.map(\.tick)
        let atD = at.map(Double.init)
        func sounding(_ tick: Double) -> Chord? {
            let i = bisectRight(atD, tick)
            return i > 0 ? chords[i - 1] : nil
        }
        let lines = sungLines(p)
        let starts = lines.map(\.startSec)
        let header = [
            p.title,
            ["調号：\(keyName(p.keyFifths))", "テンポ：\(PyText.g(p.tempoMap[0].bpm)) BPM", "拍子：\(p.beats)/\(p.beatType)", caption]
                .filter { !$0.isEmpty }.joined(separator: " / "),
        ]
        var body: [String] = []
        for span in spans(p, lastBar: last) {
            var block: [String] = []
            var cursor = span.first
            for line in lines[bisectLeft(starts, span.startSec)..<max(bisectLeft(starts, span.startSec), bisectLeft(starts, span.endSec))] {
                let lineFirst = barOf(p, line.startSec)
                block += chart(p, chords, at, cursor, min(lineFirst, span.end), pad: true, name: name)
                let anchors = lineColumns(line)
                let startTick = p.ticks(atSeconds: line.startSec)
                let endTick = p.ticks(atSeconds: line.endSec)
                var placed: [(Int, String)] = []
                if let held = sounding(startTick) { placed.append((0, name(held))) }
                let lo = bisectRight(atD, startTick), hi = bisectLeft(atD, endTick)
                if lo < hi {
                    for c in chords[lo..<hi] {
                        let col = column(line, anchors, p.seconds(atTick: Double(c.tick)))
                        placed = placed.filter { $0.0 != col } + [(col, name(c))]
                    }
                }
                let above = chordLine(line.text, placed)
                if !above.isEmpty { block.append(above) }
                block.append(line.text)
                cursor = max(cursor, barOf(p, line.endSec) + 1)
            }
            block += chart(p, chords, at, cursor, span.end, pad: true, name: name)
            if block.isEmpty { continue }
            if !span.label.isEmpty { body.append("[\(span.label)]") }
            body += block
            body.append("")
        }
        if body.isEmpty { body = ["（コードと歌詞がありません）", ""] }
        return PyText.rstrip((header + [""] + body).joined(separator: "\n")) + "\n"
    }

    // MARK: LRC

    public enum ExportError: Error, Equatable, LocalizedError {
        case noLyrics, notFretted, notDrums
        public var errorDescription: String? {
            switch self {
            case .noLyrics: return "書き出す歌詞がありません。プレイヤーで歌詞を認識してください"
            case .notFretted: return "TABはギターまたはベースのパートで書き出してください"
            case .notDrums: return "ドラム譜はドラムのパートで書き出してください"
            }
        }
    }

    /// Lyrics with line times in the LRC format that music players and lyric apps read.
    public static func lrc(_ p: Project) throws -> String {
        let lines = sungLines(p)
        if lines.isEmpty { throw ExportError.noLyrics }
        func stamp(_ seconds: Double) -> String {
            let centis = Int((seconds * 100).rounded(.toNearestOrEven))
            return String(format: "[%02d:%02d.%02d]", centis / 6000, centis / 100 % 60, centis % 100)
        }
        var out = ["[ti:\(p.title)]", "[length:\(PyText.slice(Array(stamp(p.durationSec).unicodeScalars), 1, 6))]"]
        out += lines.map { stamp($0.startSec) + PyText.collapse($0.text) }
        return out.joined(separator: "\n") + "\n"
    }

    // MARK: ChordPro

    static func ascii(_ name: String) -> String {
        name.replacingOccurrences(of: "♯", with: "#").replacingOccurrences(of: "♭", with: "b")
    }

    static func chordproKey(_ p: Project, transpose: Int) -> String {
        var fifths = p.keyFifths
        let estimate = p.analysis["key_estimate"]?.string
        let minor = p.analysis["key_estimate_fifths"]?.number == Double(fifths) && (estimate?.hasSuffix("マイナー") ?? false)
        if minor, transpose == 0, let estimate {
            return ascii(String(estimate.dropLast("マイナー".count))) + "m"
        }
        if transpose != 0 { fifths = Theory.transposedFifths(fifths, transpose) }
        let tonic = Theory.mod(fifths * 7 + (minor ? 9 : 0), 12)
        let sp = Theory.rootSpelling(tonic, keyFifths: fifths)
        return ascii(sp.step + (sp.alter > 0 ? "♯" : sp.alter < 0 ? "♭" : "")) + (minor ? "m" : "")
    }

    /// The song as ChordPro, the text format song-book apps import and transpose.
    public static func chordPro(_ p: Project, offset: Int = 0, capo: Int = 0, caption: String = "", transpose: Int = 0) -> String {
        let chords = sortedChords(p)
        let last = lastBar(p, chords)
        let name: (Chord) -> String = { "[" + ascii(chordName($0, p.keyFifths, offset)) + "]" }
        let at = chords.map(\.tick)
        let atD = at.map(Double.init)
        func sounding(_ tick: Double) -> Chord? {
            let i = bisectRight(atD, tick)
            return i > 0 ? chords[i - 1] : nil
        }
        let lines = sungLines(p)
        let starts = lines.map(\.startSec)
        func value(_ text: String) -> String {
            PyText.collapse(text.replacingOccurrences(of: "{", with: "(").replacingOccurrences(of: "}", with: ")"))
        }
        var header = [
            "{title: " + value(p.title) + "}",
            "{key: " + chordproKey(p, transpose: transpose) + "}",
            "{tempo: \(PyText.g(p.tempoMap[0].bpm))}",
            "{time: \(p.beats)/\(p.beatType)}",
        ]
        if capo != 0, offset + transpose != 0 { header.append("{capo: \(capo)}") }
        if !caption.isEmpty { header.append("{comment: " + value(caption) + "}") }
        var body: [String] = []
        for span in spans(p, lastBar: last) {
            var block: [String] = []
            var cursor = span.first
            let lo = bisectLeft(starts, span.startSec)
            for line in lines[lo..<max(lo, bisectLeft(starts, span.endSec))] {
                block += chart(p, chords, at, cursor, min(barOf(p, line.startSec), span.end), pad: false, name: name)
                let anchors = lineColumns(line)
                let startTick = p.ticks(atSeconds: line.startSec)
                let endTick = p.ticks(atSeconds: line.endSec)
                var placed: [Int: String] = [:]
                if let held = sounding(startTick) { placed[0] = name(held) }
                let a = bisectRight(atD, startTick), b = bisectLeft(atD, endTick)
                if a < b {
                    for c in chords[a..<b] { placed[column(line, anchors, p.seconds(atTick: Double(c.tick)))] = name(c) }
                }
                // Brackets in the words would read as chords.
                let words = Array(line.text.replacingOccurrences(of: "[", with: "(").replacingOccurrences(of: "]", with: ")").unicodeScalars)
                var out = ""
                var previous = 0
                for index in placed.keys.sorted() {
                    out += PyText.slice(words, previous, index) + placed[index]!
                    previous = index
                }
                block.append(out + PyText.slice(words, previous))
                cursor = max(cursor, barOf(p, line.endSec) + 1)
            }
            block += chart(p, chords, at, cursor, span.end, pad: false, name: name)
            if block.isEmpty { continue }
            if !span.label.isEmpty { body.append("{comment: " + value(span.label) + "}") }
            body += block
            body.append("")
        }
        return PyText.rstrip((header + [""] + body).joined(separator: "\n")) + "\n"
    }

    // MARK: ASCII TAB

    static func stringNames(_ track: Track) -> [String] {
        var names = track.tuning.map { pitch -> String in
            let sp = Theory.spellingFlats(pitch)
            return sp.step + (sp.alter < 0 ? "b" : "")
        }
        // The usual way to tell the two E strings apart: the high one in lower case.
        if names.count > 1, names[0] == names[names.count - 1] { names[0] = names[0].lowercased() }
        let size = names.map(PyText.count).max() ?? 0
        return names.map { PyText.ljust($0, size) }
    }

    /// The note each hammer-on, pull-off or slide leads to (model.link_targets).
    public static func linkTargets(_ notes: [Note]) -> [String: Note] {
        var byString: [Int: [Note]] = [:]
        var order: [Int] = []
        for n in notes {
            guard let s = n.string else { continue }
            if byString[s] == nil { order.append(s) }
            byString[s, default: []].append(n)
        }
        var targets: [String: Note] = [:]
        for s in order {
            let lane = byString[s]!.stableSorted { ($0.startTick, $0.pitch) < ($1.startTick, $1.pitch) }
            for (i, note) in lane.enumerated() where note.link != nil {
                if let following = lane[(i + 1)...].first(where: { $0.startTick > note.startTick }),
                   following.pitch != note.pitch,
                   following.startTick <= note.startTick + note.durationTick + Project.ppq {
                    targets[note.id] = following
                }
            }
        }
        return targets
    }

    static func tabLabel(_ note: Note, _ target: Note?) -> String {
        let fret = note.fret ?? 0
        var label = note.dead ? "x" : note.bend != 0 ? "\(fret)b\(fret + note.bend)" : String(fret)
        if note.vibrato, !note.dead { label += "~" }
        if let target {
            if note.link == .slide { label += target.pitch > note.pitch ? "/" : "\\" } else { label += target.pitch > note.pitch ? "h" : "p" }
        }
        return label
    }

    static func roundHalfEven(_ x: Double) -> Int { Int(x.rounded(.toNearestOrEven)) }

    /// The part's assigned strings and frets as text TAB, a 16th note per column.
    public static func asciiTab(_ p: Project, track: Track) throws -> String {
        guard track.instrument.isFretted else { throw ExportError.notFretted }
        let bar = p.barTicks
        let placedNotes = track.notes.filter { $0.string != nil && $0.fret != nil }
        // Eighth-note columns when nothing falls between them: half as wide, easier to read.
        var grid = 2 * tabGrid
        if placedNotes.contains(where: { ($0.startTick % bar) % grid != 0 }) || bar % grid != 0 { grid = tabGrid }
        let columns = bar / grid
        let frets = placedNotes.compactMap(\.fret)
        let links = linkTargets(placedNotes)
        var labels: [String: String] = [:]
        var labelOrder: [String] = []
        for n in placedNotes {
            if labels[n.id] == nil { labelOrder.append(n.id) }
            labels[n.id] = tabLabel(n, links[n.id])
        }
        var cell = frets.contains { $0 >= 10 } ? 3 : 2
        // Techniques widen a column ("7h9", "5b7") so the next column stays apart.
        cell = ([cell] + labels.values.map { PyText.count($0) + 1 }).max()!
        var mutedAt = Set<[Int]>()
        let unresolved = track.notes.filter { $0.string == nil }.count
        let endTick = ([p.ticks(atSeconds: p.durationSec)] + track.notes.map { Double($0.startTick + $0.durationTick) }).max()!
        let bars = max(1, (Int(endTick) + bar - 1) / bar)
        var fretsAt: [[Int]: [Int: String]] = [:]
        for note in placedNotes.stableSorted(by: { $0.startTick < $1.startTick }) {
            let b = note.startTick / bar, rest = note.startTick % bar
            let column = min(columns - 1, roundHalfEven(Double(rest) / Double(grid)))
            if fretsAt[[b, column]]?[note.string!] == nil { fretsAt[[b, column], default: [:]][note.string!] = labels[note.id] }
            if note.palmMute { mutedAt.insert([b, column]) }
        }
        let names = stringNames(track)
        let chords = sortedChords(p)
        let at = chords.map(\.tick)
        let barWidth = columns * cell + 1
        let perRow = max(1, (tabWidth - PyText.count(names[0]) - 1) / barWidth)
        let tuning = track.tuning.reversed().map { Theory.spellingFlats($0).step }.joined(separator: " ")
        var out = [
            p.title,
            "\(track.name)（チューニング：\(tuning)" + (track.capo != 0 ? "・カポ\(track.capo)" : "")
                + "／テンポ：\(PyText.g(p.tempoMap[0].bpm)) BPM／拍子：\(p.beats)/\(p.beatType)）",
            "",
        ]
        var rowStart = 0
        while rowStart < bars {
            let row = rowStart..<min(bars, rowStart + perRow)
            defer { rowStart += perRow }
            // Bars the part does not play in are left out; their numbers show the gap.
            if !row.contains(where: { b in (0..<columns).contains { fretsAt[[b, $0]] != nil } }) { continue }
            let margin = PyText.count(names[0]) + 1
            var numbers: [(Int, String)] = []
            var placed: [(Int, String)] = []
            for b in row {
                let left = margin + (b - rowStart) * barWidth
                numbers.append((left, b != 0 || p.pickupTicks == 0 ? String(b + (p.pickupTicks != 0 ? 0 : 1)) : "弱起"))
                for c in chords[bisectLeft(at, b * bar)..<bisectLeft(at, (b + 1) * bar)] {
                    let column = min(columns - 1, roundHalfEven(Double(c.tick % bar) / Double(grid)))
                    placed.append((left + column * cell, chordName(c, p.keyFifths)))
                }
            }
            if !placed.isEmpty { out.append(place(placed)) }
            out.append(place(numbers))
            if row.contains(where: { b in (0..<columns).contains { mutedAt.contains([b, $0]) } }) {
                var text = String(repeating: " ", count: PyText.count(names[0]) + 1)
                for b in row {
                    for c in 0..<columns { text += PyText.ljust(mutedAt.contains([b, c]) ? "PM" : "", cell) }
                    text += " "
                }
                out.append(PyText.rstrip(text))
            }
            for (i, stringName) in names.enumerated() {
                let s = i + 1
                var text = stringName + "|"
                for b in row {
                    for c in 0..<columns {
                        if let fret = fretsAt[[b, c]]?[s] { text += PyText.ljust(fret, cell, "-") } else { text += String(repeating: "-", count: cell) }
                    }
                    text += "|"
                }
                out.append(text)
            }
            out.append("")
        }
        let marks = labelOrder.map { labels[$0]! }.joined()
        let used = [
            ("h：ハンマリング　p：プリング", marks.contains("h") || marks.contains("p")),
            ("/ \\：スライド", marks.contains("/") || marks.contains("\\")),
            ("b：ベンド（後の数字は到達する音のフレット）", placedNotes.contains { $0.bend != 0 }),
            ("~：ビブラート", placedNotes.contains { $0.vibrato }),
            ("x：ブラッシング（音程のないミュート音）", placedNotes.contains { $0.dead }),
            ("PM：ブリッジミュート", !mutedAt.isEmpty),
        ].filter(\.1).map(\.0)
        if !used.isEmpty { out.append("奏法：" + used.joined(separator: "　")) }
        if unresolved > 0 { out.append("※ 弦・フレットが未確定の音（\(unresolved)個）は省略しました") }
        if frets.isEmpty { out.append("（弦・フレットが割り当てられた音符がありません）") }
        return PyText.rstrip(out.joined(separator: "\n")) + "\n"
    }

    // MARK: Drum TAB

    static let drumLines: [(Int, String, String)] = [(42, "HH", "x"), (38, "SD", "o"), (36, "BD", "o")]

    /// Hi-hat, snare and kick hits as a text drum TAB, a 16th note per column.
    public static func drumTab(_ p: Project, track: Track) throws -> String {
        guard track.instrument == .drums else { throw ExportError.notDrums }
        let bar = p.barTicks
        let hits = track.notes
        var grid = 2 * tabGrid
        if hits.contains(where: { ($0.startTick % bar) % grid != 0 }) || bar % grid != 0 { grid = tabGrid }
        let columns = bar / grid
        let endTick = ([p.ticks(atSeconds: p.durationSec)] + track.notes.map { Double($0.startTick + $0.durationTick) }).max()!
        let bars = max(1, (Int(endTick) + bar - 1) / bar)
        var marks: [[Int]: Set<Int>] = [:]
        for n in hits {
            let b = n.startTick / bar, rest = n.startTick % bar
            marks[[b, min(columns - 1, roundHalfEven(Double(rest) / Double(grid)))], default: []].insert(n.pitch)
        }
        let barWidth = columns + 1
        let perRow = max(1, (tabWidth - 3) / barWidth)
        var out = [
            p.title,
            "\(track.name)（テンポ：\(PyText.g(p.tempoMap[0].bpm)) BPM／拍子：\(p.beats)/\(p.beatType)／\(grid == tabGrid ? "16分" : "8分")音符が1文字）",
            "",
        ]
        var rowStart = 0
        while rowStart < bars {
            let row = rowStart..<min(bars, rowStart + perRow)
            defer { rowStart += perRow }
            if !row.contains(where: { b in (0..<columns).contains { marks[[b, $0]] != nil } }) { continue }
            out.append(place(row.map { b in
                (3 + (b - rowStart) * barWidth, b != 0 || p.pickupTicks == 0 ? String(b + (p.pickupTicks != 0 ? 0 : 1)) : "弱起")
            }))
            for (key, label, mark) in drumLines {
                var text = label + "|"
                for b in row {
                    text += (0..<columns).map { marks[[b, $0]]?.contains(key) == true ? mark : "-" }.joined()
                    text += "|"
                }
                out.append(text)
            }
            out.append("")
        }
        if hits.isEmpty { out.append("（書き出す音符がありません）") }
        return PyText.rstrip(out.joined(separator: "\n")) + "\n"
    }
}
