import XCTest
@testable import OtoutsushiKit

/// Ported from src/barRangeModel.test.ts, src/trainer.test.ts, src/mixer.test.ts and the
/// naming cases of src/types.test.ts.
final class BarRangeTests: XCTestCase {
    func span(_ s: Double, _ e: Double) -> TimeSpan { TimeSpan(start: s, end: e) }

    func testListsBarLines() {
        XCTAssertEqual(BarRange.barLines(song()).map(\.sec), [0, 2, 4, 6, 8])
        XCTAssertEqual(BarRange.measureRange(song())!.first, 1)
        XCTAssertEqual(BarRange.measureRange(song())!.last, 5)
    }

    func testSpansMeasures() {
        XCTAssertEqual(BarRange.measuresSpan(song(), first: 2, last: 3), span(2, 6))
        XCTAssertEqual(BarRange.measuresSpan(song(), first: 5, last: 5), span(8, 10))
        XCTAssertNil(BarRange.measuresSpan(song(), first: 3, last: 2))
        XCTAssertNil(BarRange.measuresSpan(song(), first: 6, last: 6))
    }

    func testSnapsToBars() {
        XCTAssertEqual(BarRange.snapToBars(song(), span(2.3, 5.4)), span(2, 6))
        XCTAssertEqual(BarRange.snapToBars(song(), span(2.3, 2.6)), span(2, 4))
        XCTAssertEqual(BarRange.snapToBars(song(), span(7.5, 9.9)), span(8, 10))
    }

    func testNamesMeasures() {
        let m = BarRange.spanMeasures(song(), span(2, 6))!
        XCTAssertEqual([m.first, m.last], [2, 3])
        XCTAssertTrue(m.aligned)
        XCTAssertTrue(BarRange.spanMeasures(song(), span(2.01, 5.99))!.aligned)
        let off = BarRange.spanMeasures(song(), span(2.5, 5))!
        XCTAssertEqual([off.first, off.last], [2, 3])
        XCTAssertFalse(off.aligned)
        XCTAssertEqual(BarRange.label(song(), span(2, 6)), "2〜3小節（0:02〜0:06）")
        XCTAssertEqual(BarRange.label(song(), span(2.5, 5)), "2〜3小節の途中")
    }

    func testShiftsSpans() {
        XCTAssertEqual(BarRange.shiftSpan(song(), span(2, 6), direction: 1), span(6, 10))
        XCTAssertEqual(BarRange.shiftSpan(song(), span(6, 10), direction: -1), span(2, 6))
        XCTAssertEqual(BarRange.shiftSpan(song(), span(4, 8), direction: 1), span(8, 10))
        XCTAssertNil(BarRange.shiftSpan(song(), span(2, 6), direction: -1))
        XCTAssertNil(BarRange.shiftSpan(song(), span(8, 10), direction: 1))
        XCTAssertNil(BarRange.shiftSpan(song(), span(2.5, 6), direction: 1))
    }

    func testPickupIsBarZero() {
        let p = song(pickup: 480, firstBeat: -1.5)
        let lines = BarRange.barLines(p)
        XCTAssertEqual(lines.map(\.index), [0, 1, 2, 3, 4, 5])
        XCTAssertEqual(lines.map(\.sec), [0, 0.5, 2.5, 4.5, 6.5, 8.5])
        XCTAssertEqual(BarRange.measuresSpan(p, first: 0, last: 1), span(0, 2.5))
    }

    func testTempoChangesAndEarlyBarLine() {
        let p = song(tempo: [TempoPoint(tick: 0, bpm: 120), TempoPoint(tick: 1920, bpm: 60)])
        XCTAssertEqual(BarRange.barLines(p).map(\.sec), [0, 2, 6])
        XCTAssertEqual(BarRange.measuresSpan(p, first: 2, last: 2), span(2, 6))
        XCTAssertEqual(BarRange.barLines(song(firstBeat: -0.5)).map(\.sec), [0, 1.5, 3.5, 5.5, 7.5, 9.5])
    }
}

final class TrainerTests: XCTestCase {
    func testSpeedsUpToTarget() {
        let t = Trainer(start: 0.7, step: 0.05, every: 2, target: 0.8)
        XCTAssertEqual([0, 1, 2, 3, 4, 5, 6, 40].map(t.rate(afterLaps:)), [0.7, 0.7, 0.75, 0.75, 0.8, 0.8, 0.8, 0.8])
    }

    func testCountsLapsToNextStep() {
        let t = Trainer(start: 0.7, step: 0.1, every: 3, target: 0.9)
        XCTAssertEqual([0, 1, 2, 3, 5, 6].map(t.lapsToNextStep), [3, 2, 1, 3, 1, nil])
    }

    func testKeepsSettingsInRange() {
        XCTAssertEqual(Trainer(start: 0.1, step: 0, every: 0, target: 9).validated, Trainer(start: 0.5, step: 0.01, every: 1, target: 1.5))
        XCTAssertEqual(Trainer(start: 1.2, step: 0.05, every: 2, target: 0.8).validated.target, 1.2)
    }
}

final class MixerTests: XCTestCase {
    let channels = [
        MixerChannel(id: "g", kind: .stem, name: "g", trackIDs: ["g", "copy"], path: "g.wav", offsetSec: 0),
        MixerChannel(id: "b", kind: .stem, name: "b", trackIDs: ["b"], path: "b.wav", offsetSec: 0),
    ]

    func state(_ volumes: [String: Double] = [:], muted: Set<String> = [], solo: String? = nil) -> MixerState {
        var s = MixerState()
        s.volumes = volumes
        s.muted = muted
        s.solo = solo
        return s
    }

    /// The gains the desktop gives each channel ("other", then the stems).
    func heard(_ s: MixerState) -> [Double] {
        let g = MixerChannel.renderGains(channels, s)
        return [g.original] + g.stems.map { $0 + g.original }
    }

    func testVolumesMutesSolo() {
        let volumes = ["g": 0.5, "other": 0.8]
        XCTAssertEqual(heard(state(volumes)), [0.8, 0.5, 1])
        XCTAssertEqual(heard(state(volumes, muted: ["b", "other"])), [0, 0.5, 0])
        XCTAssertEqual(heard(state(volumes, muted: ["g"], solo: "b")), [0, 0, 1])
        XCTAssertEqual(heard(state(volumes, solo: "other")), [0.8, 0, 0])
    }

    func testSharedStemFollowsAnyHeardPart() {
        XCTAssertEqual(heard(state(muted: ["g"]))[1], 1)
        XCTAssertEqual(heard(state(muted: ["g", "copy"]))[1], 0)
        XCTAssertEqual(MixerChannel.renderGains([], state(solo: "g")).original, 1)
    }

    func testChannelsGroupSharedStems() {
        var p = song()
        p.tracks = [
            Track(id: "a", name: "ギター", instrument: .guitar, stem: "analysis/r/guitar.wav"),
            Track(id: "b", name: "ギター2", instrument: .guitar, stem: "analysis/r/guitar.wav"),
            Track(id: "c", name: "ベース", instrument: .bass, stem: "analysis/r/bass.wav"),
            Track(id: "d", name: "メモ", instrument: .vocals),
        ]
        p.extraStems = [ExtraStem(id: "e", name: "コーラス", stem: "analysis/r/backing.wav")]
        let c = MixerChannel.channels(p)
        XCTAssertEqual(c.map(\.trackIDs), [["a", "b"], ["c"], ["e"]])
    }
}

final class TheoryTests: XCTestCase {
    func chord(_ root: Int, _ q: ChordQuality = .major) -> Chord { Chord(tick: 0, root: root, quality: q) }

    func testChordNames() {
        XCTAssertEqual(Theory.chordName(chord(1), keyFifths: 0), "C♯")
        XCTAssertEqual(Theory.chordName(chord(3, .minor), keyFifths: 0), "E♭m")
        XCTAssertEqual(Theory.chordName(chord(1), keyFifths: -2), "D♭")
        XCTAssertEqual(Theory.chordName(chord(10, .seventh), keyFifths: 3), "A♯7")
        // Shapes: a G sounding with a capo on 2 is played as an F shape.
        XCTAssertEqual(Theory.chordName(chord(7), keyFifths: 1, offset: 2), "F")
    }

    func testDegrees() {
        // F G Em Am in C: IV V IIIm VIm
        XCTAssertEqual([chord(5), chord(7), chord(4, .minor), chord(9, .minor)].map { Theory.degreeName($0, keyFifths: 0) }, ["IV", "V", "IIIm", "VIm"])
        XCTAssertEqual(Theory.degreeName(chord(7), keyFifths: 1), "I")
        XCTAssertEqual(Theory.degreeKeyLabel(1), "I = G")
        XCTAssertEqual(Theory.degreeKeyLabel(-3), "I = E♭")
    }

    func testKeyAndTuningLabels() {
        XCTAssertEqual(Theory.keySignatureLabel(1), "♯1（G / Em）")
        XCTAssertEqual(Theory.keySignatureLabel(0), "なし（C / Am）")
        XCTAssertEqual(Theory.keySignatureLabel(-3), "♭3（E♭ / Cm）")
        var t = Track(name: "g", instrument: .guitar, capo: 2)
        XCTAssertEqual(Theory.tuningLabel(t), "レギュラー（E）・カポ2")
        XCTAssertEqual(Theory.shapeOffset(t), 2)
        t.tuning = [62, 57, 53, 48, 43, 38]
        XCTAssertEqual(Theory.tuningLabel(t), "全音下げ（D）・カポ2")
        XCTAssertEqual(Theory.shapeOffset(t), 0)
        t.tuning = [64, 59, 55, 50, 45, 38]
        XCTAssertEqual(Theory.tuningLabel(t), "ドロップD・カポ2")
        XCTAssertFalse(Theory.evenlyTuned(t))
        XCTAssertEqual(Theory.pitchName(60), "C4")
        XCTAssertEqual(Theory.pitchName(63, flats: true), "E♭4")
    }

    func testSecondsAndTicksRoundTrip() {
        let p = song(tempo: [TempoPoint(tick: 0, bpm: 120), TempoPoint(tick: 1920, bpm: 60)])
        XCTAssertEqual(p.seconds(atTick: 1920), 2)
        XCTAssertEqual(p.seconds(atTick: 2400), 3)
        XCTAssertEqual(p.ticks(atSeconds: 3), 2400)
        XCTAssertEqual(p.bpm(atTick: 2000), 60)
    }
}

final class VoicingTests: XCTestCase {
    func testShapes() {
        XCTAssertEqual(Voicings.voicings(root: 0, quality: .major)[0].frets, [-1, 3, 2, 0, 1, 0])
        XCTAssertEqual(Voicings.voicings(root: 5, quality: .major)[0], Voicing(frets: [1, 3, 3, 2, 1, 1], barre: 1))
        // Every shape plays its root.
        let std = [40, 45, 50, 55, 59, 64]
        for root in 0..<12 {
            for q in ChordQuality.allCases {
                let list = Voicings.voicings(root: root, quality: q)
                XCTAssertFalse(list.isEmpty)
                for v in list {
                    let pcs = v.frets.enumerated().compactMap { $0.element < 0 ? nil : (std[$0.offset] + $0.element) % 12 }
                    XCTAssertTrue(pcs.contains(root), "\(root) \(q)")
                    XCTAssertLessThanOrEqual(v.frets.max()!, 15)
                }
            }
        }
    }

    func testDiagramFollowsCapoAndSavedChoice() {
        var p = song()
        let t = Track(name: "g", instrument: .guitar, capo: 2)
        // A sounds with capo 2 as a G shape.
        let a = Chord(tick: 0, root: 9)
        XCTAssertEqual(Voicings.diagram(for: a, track: t, project: p), Voicing(frets: [3, 2, 0, 0, 0, 3], barre: nil))
        p.voicings["G"] = 1
        XCTAssertEqual(Voicings.diagram(for: a, track: t, project: p), Voicings.voicings(root: 7, quality: .major)[1])
        var bass = t
        bass.instrument = .bass
        XCTAssertNil(Voicings.diagram(for: a, track: bass, project: p))
    }

    func testCapoSuggestions() {
        var p = song(duration: 8)
        // B♭ F Gm E♭: all barre chords; capo 3 turns them into G D Em C.
        p.chords = [(0, 10, ChordQuality.major), (1920, 5, .major), (3840, 7, .minor), (5760, 3, .major)].map { Chord(tick: $0.0, root: $0.1, quality: $0.2) }
        let t = Track(name: "g", instrument: .guitar)
        let options = Capo.options(p, track: t)!
        XCTAssertEqual(options[0].open, 0)
        XCTAssertEqual(options[3].open, 1)
        XCTAssertEqual(options[3].shapes, ["G", "D", "Em", "C"])
        XCTAssertEqual(Capo.suggestions(options, current: 0).first?.capo, 3)
    }
}

final class ChordNamingTests: XCTestCase {
    func testPlayerNamesFollowKeyChangeAndShapes() {
        var p = song()
        p.keyFifths = 1
        p.chords = [Chord(tick: 0, root: 7), Chord(tick: 1920, root: 4, quality: .minor)]
        let capo = Track(name: "ギター", instrument: .guitar, capo: 2)
        XCTAssertEqual(ChordNaming(project: p, track: capo, notation: .sounding).playerName(p.chords[0]), "G")
        XCTAssertEqual(ChordNaming(project: p, track: capo, notation: .shape).playerName(p.chords[0]), "F")
        XCTAssertEqual(ChordNaming(project: p, track: capo, notation: .sounding, semitones: 2).playerName(p.chords[0]), "A")
        XCTAssertEqual(ChordNaming(project: p, track: capo, notation: .degree, semitones: 2).playerName(p.chords[1]), "VIm")
        // The sheet stays in the recording's key unless asked to follow the playback key.
        XCTAssertEqual(ChordNaming(project: p, track: capo, notation: .sounding, semitones: 2).sheetName(p.chords[0]), "G")
        let keyed = ChordNaming(project: p, track: capo, notation: .sounding, semitones: 2, sheetInPlaybackKey: true)
        XCTAssertEqual(keyed.sheetName(p.chords[0]), "A")
        XCTAssertEqual(keyed.sheetCaption, "キー+2に移調（実音で表記）")
        XCTAssertEqual(ChordNaming(project: p, track: capo, notation: .shape).sheetCaption, "ギター：レギュラー（E）・カポ2（押さえ方で表記）")
        XCTAssertEqual(ChordNaming(project: p, track: capo, notation: .degree).sheetCaption, "度数で表記（I = G）")
    }

    func testExportedTextUsesTheNaming() {
        var p = song()
        p.chords = [Chord(tick: 0, root: 9)]
        let capo = Track(name: "ギター", instrument: .guitar, capo: 2)
        let naming = ChordNaming(project: p, track: capo, notation: .shape)
        XCTAssertTrue(naming.chordSheetText().contains("| G "))
        XCTAssertTrue(naming.chordProText().contains("{capo: 2}"))
        XCTAssertTrue(naming.chordProText().contains("[G]"))
    }
}

final class TimelineTests: XCTestCase {
    func testCurrentIndex() {
        XCTAssertEqual(Timeline.currentIndex([0, 2, 4], -1), -1)
        XCTAssertEqual(Timeline.currentIndex([0, 2, 4], 0), 0)
        XCTAssertEqual(Timeline.currentIndex([0, 2, 4], 3.9), 1)
        XCTAssertEqual(Timeline.currentIndex([0, 2, 4], 9), 2)
    }

    func testChordSpansAndBeats() {
        var p = song()
        p.chords = [Chord(tick: 1920, root: 0), Chord(tick: 0, root: 7)]
        let spans = Timeline.chordSpans(p)
        XCTAssertEqual(spans.map(\.chord.root), [7, 0])
        XCTAssertEqual(spans.map(\.end), [2, 10])
        let beats = Timeline.beats(p, in: TimeSpan(start: 0, end: 2.6))
        XCTAssertEqual(beats.map(\.sec), [0, 0.5, 1, 1.5, 2, 2.5])
        XCTAssertEqual(beats.map(\.downbeat), [true, false, false, false, true, false])
    }

    func testChordSheetBars() {
        var p = song(duration: 8)
        p.chords = [Chord(tick: 0, root: 7), Chord(tick: 1920 * 2 + 960, root: 0)]
        p.sections = [Section(startSec: 0, label: "Aメロ"), Section(startSec: 4, label: "サビ")]
        p.lyrics = [LyricLine(startSec: 2, endSec: 4, text: "こんにちは 世界",
                              words: [LyricWord(startSec: 2, endSec: 3, text: "こんにちは"), LyricWord(startSec: 4.1, endSec: 4.5, text: " 世界")])]
        let bars = ChordSheetModel.bars(p) { Theory.chordName($0, keyFifths: 0) }
        XCTAssertEqual(bars.count, 4)
        XCTAssertEqual(bars[0].chords.map(\.name), ["G"])
        // A chord held over the bar line is named again.
        XCTAssertEqual(bars[1].chords.map(\.name), ["G"])
        XCTAssertTrue(bars[1].chords[0].carried)
        XCTAssertEqual(bars[2].chords.map(\.name), ["G", "C"])
        XCTAssertEqual(bars[0].section, "Aメロ")
        XCTAssertEqual(bars[2].section, "サビ")
        XCTAssertEqual(bars[1].lyrics, "こんにちは")
        XCTAssertEqual(bars[2].lyrics, "世界")
        XCTAssertEqual(bars[2].start, 4)
    }

    func testChordBeforeThePickupIsNamedOnceInTheFirstBar() {
        // Chords are estimated before a pickup is set, so one can sit before its first beat.
        var p = song(duration: 8, pickup: 480)
        p.chords = [Chord(tick: 0, root: 7), Chord(tick: 1920 + 960, root: 0)]
        let bars = ChordSheetModel.bars(p) { Theory.chordName($0, keyFifths: 0) }
        XCTAssertEqual(bars[0].startTick, 1440)
        XCTAssertEqual(bars[0].chords.map(\.name), ["G"])
        // Shown as the bar's own chord, as the desktop's sheet writes it at the score start.
        XCTAssertFalse(bars[0].chords[0].carried)
        XCTAssertEqual(bars[1].chords.map(\.name), ["G", "C"])
    }

    func testStemOffsetInFramesTruncatesAsTheDesktopCutsStems() {
        // engine.py cuts a stem at int(stem_offset_sec * rate) and mixer.py subtracts it
        // there; one frame off leaves the muted part audible as x[n] - x[n-1].
        let c = MixerChannel(id: "g", kind: .stem, name: "g", trackIDs: ["g"], path: "g.wav", offsetSec: 7.777777)
        XCTAssertEqual(c.offsetFrames(sampleRate: 44100), 342999)
        let exact = MixerChannel(id: "g", kind: .stem, name: "g", trackIDs: ["g"], path: "g.wav", offsetSec: 2)
        XCTAssertEqual(exact.offsetFrames(sampleRate: 44100), 88200)
    }
}
