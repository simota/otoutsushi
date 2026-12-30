import XCTest
@testable import OtoutsushiKit

final class ProjectFileTests: XCTestCase {
    func json(_ s: String) -> Data { Data(s.utf8) }

    func testReadsOldFormatsWithDefaults() throws {
        let p = try ProjectFile.parse(json(#"{"title":"古い曲","duration_sec":30,"tracks":[{"name":"ギター","instrument":"guitar","tuning":[64,59,55,50,45,40],"notes":[{"pitch":64,"onset_sec":0,"offset_sec":1,"start_tick":0,"duration_tick":480,"string":1,"fret":0}]}]}"#))
        XCTAssertEqual(p.schemaVersion, 1)
        XCTAssertEqual(p.tempoMap, [TempoPoint(tick: 0, bpm: 120)])
        XCTAssertEqual(p.tracks[0].notes[0].originPitch, 64)
        XCTAssertEqual(p.lyrics, [])
        XCTAssertEqual(p.audio, "audio/original.wav")
    }

    func testTellsNewerFormatFromDamage() {
        XCTAssertThrowsError(try ProjectFile.parse(json(#"{"schema_version":7,"title":"x","duration_sec":3}"#))) {
            XCTAssertEqual($0 as? ProjectError, .newerFormat)
        }
        XCTAssertThrowsError(try ProjectFile.parse(json("{not json"))) { XCTAssertEqual($0 as? ProjectError, .damaged) }
        XCTAssertThrowsError(try ProjectFile.parse(json(#"{"schema_version":true,"title":"x","duration_sec":3}"#))) {
            XCTAssertEqual($0 as? ProjectError, .invalid("形式番号"))
        }
        XCTAssertThrowsError(try ProjectFile.parse(json(#"{"schema_version":0,"title":"x","duration_sec":3}"#)))
        XCTAssertThrowsError(try ProjectFile.parse(json("[1]")))
    }

    func testRejectsPathsOutsideTheFolder() {
        for bad in ["../x.wav", "/etc/passwd", "a/../../x", "", "~/x"] {
            XCTAssertFalse(ProjectFile.isInsideFolder(bad), bad)
        }
        XCTAssertTrue(ProjectFile.isInsideFolder("analysis/run-1/guitar.wav"))
        XCTAssertThrowsError(try ProjectFile.parse(json(#"{"title":"x","duration_sec":3,"audio":"../a.wav"}"#)))
    }

    func testRejectsInconsistentScores() {
        XCTAssertThrowsError(try ProjectFile.parse(json(#"{"title":"x","duration_sec":3,"tempo_map":[{"tick":10,"bpm":120}]}"#)))
        XCTAssertThrowsError(try ProjectFile.parse(json(#"{"title":"x","duration_sec":3,"tracks":[{"name":"b","instrument":"bass","tuning":[1,2,3]}]}"#)))
        XCTAssertThrowsError(try ProjectFile.parse(json(#"{"title":"x","duration_sec":3,"sections":[{"start_sec":2,"label":"b"},{"start_sec":1,"label":"a"}]}"#)))
        XCTAssertThrowsError(try ProjectFile.parse(json(#"{"title":"x","duration_sec":0}"#)))
        // Positions the desktop rejects (model.py: 0...2,937,600 on a 20-tick grid); a huge
        // one would otherwise overflow where the chord sheet adds a note's length.
        let guitar = #"{"name":"g","instrument":"guitar","tuning":[64,59,55,50,45,40],"notes":[NOTE]}"#
        for note in [
            #"{"pitch":64,"onset_sec":0,"offset_sec":1,"start_tick":9223372036854775000,"duration_tick":1000}"#,
            #"{"pitch":64,"onset_sec":0,"offset_sec":1,"start_tick":0,"duration_tick":9223372036854775000}"#,
            #"{"pitch":64,"onset_sec":0,"offset_sec":1,"start_tick":10,"duration_tick":480}"#,
            #"{"pitch":64,"onset_sec":0,"offset_sec":1,"start_tick":0,"duration_tick":2937620}"#,
        ] {
            let track = guitar.replacingOccurrences(of: "NOTE", with: note)
            XCTAssertThrowsError(try ProjectFile.parse(json(#"{"title":"x","duration_sec":3,"tracks":["# + track + "]}")), note)
        }
        for tick in ["9223372036854775000", "10", "2937620"] {
            XCTAssertThrowsError(try ProjectFile.parse(json(#"{"title":"x","duration_sec":3,"chords":[{"tick":"# + tick + #","onset_sec":0,"root":0}]}"#)), tick)
        }
        XCTAssertNoThrow(try ProjectFile.parse(json(#"{"title":"x","duration_sec":3,"chords":[{"tick":2937600,"onset_sec":0,"root":0}]}"#)))
    }

    func testWritesWhatTheDesktopReads() throws {
        var p = Project(title: "新しい曲", durationSec: 12.5, waveform: [0, 0.5], audioHash: "ab")
        p.analysis = ["key_estimate": .string("Gメジャー"), "key_estimate_fifths": .number(1), "ratio": .number(0.25)]
        let data = try ProjectFile.encode(p)
        let object = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        // Every field the desktop model requires, in its snake_case names.
        for key in ["schema_version", "id", "revision", "title", "audio", "audio_hash", "duration_sec", "sample_rate", "waveform",
                    "tempo_map", "beats", "beat_type", "pickup_ticks", "first_beat_sec", "key_fifths", "tracks", "chords",
                    "deleted_chords", "voicings", "warnings", "analysis", "sections", "lyrics", "extra_stems"] {
            XCTAssertNotNil(object[key], key)
        }
        XCTAssertEqual(object.count, 24)
        XCTAssertEqual(p.id.count, 32)
        XCTAssertEqual(try ProjectFile.parse(data), p)
        XCTAssertEqual(p.estimatedKey?.fifths, 1)
    }

    func testRoundTripsEverySavedSong() throws {
        for c in TextExportParityTests.cases {
            let again = try ProjectFile.parse(try ProjectFile.encode(c.project))
            XCTAssertEqual(again, c.project, "seed \(c.seed)")
        }
    }
}

final class WAVTests: XCTestCase {
    func testWritesAndReadsFloatWAV() throws {
        let url = temporaryFolder().appendingPathComponent("a.wav")
        try writeWAV(url, rate: 44100, channels: [[0, 0.5, -1], [0.25, 0, 1]])
        let wav = try WAVFile(url: url)
        XCTAssertEqual([wav.sampleRate, wav.channels, wav.frames], [44100, 2, 3])
        XCTAssertEqual(wav.encoding, .float32)
        XCTAssertEqual(wav.peaks(blocks: 3), [0.25, 0.5, 1])
    }

    func testReadsPCM16Mono() throws {
        var d = Data()
        func u32(_ v: UInt32) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        func u16(_ v: UInt16) { withUnsafeBytes(of: v.littleEndian) { d.append(contentsOf: $0) } }
        d.append(contentsOf: Array("RIFF".utf8)); u32(40); d.append(contentsOf: Array("WAVE".utf8))
        // An unrelated chunk before the format, as some writers add.
        d.append(contentsOf: Array("LIST".utf8)); u32(3); d.append(contentsOf: [1, 2, 3, 0])
        d.append(contentsOf: Array("fmt ".utf8)); u32(16); u16(1); u16(1); u32(8000); u32(16000); u16(2); u16(16)
        d.append(contentsOf: Array("data".utf8)); u32(4); u16(UInt16(bitPattern: 16384)); u16(UInt16(bitPattern: -32768))
        let wav = try WAVFile(data: d)
        XCTAssertEqual(wav.encoding, .int16)
        XCTAssertEqual(wav.frames, 2)
        var l: [Float] = [0, 0], r: [Float] = [0, 0]
        wav.mix(start: 0, count: 2, gain: 1, left: &l, right: &r)
        XCTAssertEqual(l, [0.5, -1])
        XCTAssertEqual(r, l)
    }

    func testRejectsOtherFiles() {
        XCTAssertThrowsError(try WAVFile(data: Data("ID3 not a wave".utf8)))
    }

    func testSHA256() {
        XCTAssertEqual(SHA256Digest.hex(of: Data()), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
        XCTAssertEqual(SHA256Digest.hex(of: Data("abc".utf8)), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
        XCTAssertEqual(SHA256Digest.hex(of: Data(repeating: 0x61, count: 1_000_000)), "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0")
    }
}

final class MixRendererTests: XCTestCase {
    var folder: URL!
    override func setUp() { folder = temporaryFolder() }

    /// An original of 1, 2, 3… and a stem of 0.5 from frame 2, at 1000 Hz.
    func renderer(frames: Int = 10, stemOffset: Int = 2) throws -> MixRenderer {
        let o = folder.appendingPathComponent("o.wav"), s = folder.appendingPathComponent("s.wav")
        try writeWAV(o, channels: [(1...frames).map(Float.init), (1...frames).map { -Float($0) }])
        try writeWAV(s, channels: [[0.5, 0.5, 0.5]])
        return try MixRenderer(original: WAVFile(url: o), stems: [.init(file: WAVFile(url: s), offsetFrames: stemOffset)], durationSec: Double(frames) / 1000)
    }

    func testSilentUntilPlaying() throws {
        let r = try renderer()
        XCTAssertEqual(r.pull(4).0, [0, 0, 0, 0])
    }

    func testUnityGainIsTheOriginal() throws {
        let r = try renderer()
        r.setGains(original: 1, stems: [0])
        r.play()
        let (l, right) = r.pull(4)
        XCTAssertEqual(l, [1, 2, 3, 4])
        XCTAssertEqual(right, [-1, -2, -3, -4])
        XCTAssertEqual(r.currentTime, 0.004, accuracy: 1e-9)
    }

    func testStemGainAtItsOffset() throws {
        let r = try renderer()
        // Part at 0, rest at 1: original + stem·(0 − 1).
        let g = MixerChannel.renderGains([MixerChannel(id: "g", kind: .stem, name: "g", trackIDs: ["g"], path: "", offsetSec: 0)], {
            var s = MixerState(); s.muted = ["g"]; return s
        }())
        r.setGains(original: g.original, stems: g.stems)
        r.play()
        XCTAssertEqual(r.pull(6).0, [1, 2, 2.5, 3.5, 4.5, 6])
    }

    func testLoopsAndCountsLaps() throws {
        let r = try renderer()
        r.setGains(original: 1, stems: [0])
        r.setLoop(TimeSpan(start: 0.002, end: 0.004))
        // The loop is shorter than the minimum: it is ignored.
        r.play()
        XCTAssertEqual(r.pull(3).0, [1, 2, 3])
    }

    func testLongLoopRepeats() throws {
        let r = try renderer(frames: 300)
        r.setGains(original: 1, stems: [0])
        r.setLoop(TimeSpan(start: 0.1, end: 0.2))
        r.seek(to: 0.19)
        r.play()
        let (l, _) = r.pull(20)
        XCTAssertEqual(Array(l.prefix(12)), (191...200).map(Float.init) + [101, 102])
        XCTAssertEqual(r.laps, 1)
    }

    func testStopsAtTheEnd() throws {
        let r = try renderer(frames: 5)
        r.setGains(original: 1, stems: [0])
        r.play()
        XCTAssertEqual(r.pull(8).0, [1, 2, 3, 4, 5, 0, 0, 0])
        XCTAssertTrue(r.ended)
        XCTAssertFalse(r.isPlaying)
        // Playing again starts over.
        r.play()
        XCTAssertEqual(r.pull(2).0, [1, 2])
    }

    func testCountInPrecedesTheMusic() throws {
        let r = try renderer(frames: 300)
        r.setGains(original: 0, stems: [0])
        r.startCountIn(beats: 2, secondsPerBeat: 0.05)
        r.play()
        let (l, _) = r.pull(100)
        XCTAssertTrue(r.isPlaying)
        XCTAssertEqual(r.currentTime, 0)
        XCTAssertGreaterThan(l.map(abs).max()!, 0.1)
        _ = r.pull(10)
        XCTAssertEqual(r.currentTime, 0.01, accuracy: 1e-9)
    }

    func testMetronomeClicksOnBeats() throws {
        let r = try renderer(frames: 300)
        r.setGains(original: 0, stems: [0])
        r.setClicks([(0.1, true)], enabled: true)
        r.play()
        let (l, _) = r.pull(200)
        XCTAssertEqual(l[0..<100].map(abs).max(), 0)
        XCTAssertGreaterThan(l[100..<130].map(abs).max()!, 0)
        XCTAssertEqual(l[131..<200].map(abs).max(), 0)
    }

    func testRejectsMismatchedStem() throws {
        let o = folder.appendingPathComponent("o.wav"), s = folder.appendingPathComponent("s.wav")
        try writeWAV(o, rate: 44100, channels: [[1]])
        try writeWAV(s, rate: 48000, channels: [[1]])
        XCTAssertThrowsError(try MixRenderer(original: WAVFile(url: o), stems: [.init(file: WAVFile(url: s), offsetFrames: 0)], durationSec: 1))
    }
}

final class LibraryTests: XCTestCase {
    var desktop: URL!
    var library: Library!

    override func setUp() {
        desktop = temporaryFolder()
        library = Library(folder: temporaryFolder().appendingPathComponent("projects"))
    }

    /// A song folder as the desktop leaves it, with caches the phone does not need.
    func makeDesktopSong(title: String = "練習曲", id: String = "p1", stem: Bool = true) throws -> URL {
        let root = desktop.appendingPathComponent(UUID().uuidString)
        try writeWAV(root.appendingPathComponent("audio/original.wav"), channels: [[0.1, 0.2]])
        var p = Project(id: id, title: title, durationSec: 0.002)
        if stem {
            try writeWAV(root.appendingPathComponent("analysis/run1/guitar.wav"), channels: [[0.1, 0.1]])
            p.tracks = [Track(name: "ギター", instrument: .guitar, stem: "analysis/run1/guitar.wav")]
        }
        try ProjectFile.save(p, to: root)
        try writeWAV(root.appendingPathComponent("practice/mixer-x/other.wav"), channels: [[0]])
        try writeWAV(root.appendingPathComponent("analysis/old-run/guitar.wav"), channels: [[0]])
        return root
    }

    // MARK: Playlist bundles

    func testExportsAndImportsAPlaylistWithItsSongs() throws {
        let a = try library.importSong(from: makeDesktopSong(title: "一曲目", id: "a"))
        let b = try library.importSong(from: makeDesktopSong(title: "二曲目", id: "b", stem: false))
        try PlaybackFile.saveVolume(0.6, to: a)
        let practice = PracticeSettings(mixer: PracticeMixer(muted: ["guitar"]), gap: PracticeGap(seconds: 2, countIn: true))
        let list = Playlist(name: "ライブ", items: [
            PlaylistItem(root: b.lastPathComponent, title: "二曲目", durationSec: 0.002),
            PlaylistItem(root: "消えた曲", title: "消えた曲", durationSec: 1),
            PlaylistItem(root: a.lastPathComponent, title: "一曲目", durationSec: 0.002, practice: practice),
        ], normalize: true)
        let (bundle, skipped) = try PlaylistBundle.export(list, from: library, to: temporaryFolder())
        XCTAssertEqual(bundle.lastPathComponent, "ライブ")
        XCTAssertEqual(skipped, ["消えた曲"])
        let fm = FileManager.default
        XCTAssertTrue(fm.fileExists(atPath: bundle.appendingPathComponent("songs/一曲目/analysis/run1/guitar.wav").path))

        // Another phone: the songs arrive in its library, in order, with their settings.
        let other = Library(folder: temporaryFolder().appendingPathComponent("projects"))
        let existing = try other.importSong(from: makeDesktopSong(title: "一曲目", id: "x"))
        let (name, items, failures, normalize) = try PlaylistBundle.importBundle(bundle, into: other)
        XCTAssertTrue(normalize)
        XCTAssertEqual(name, "ライブ")
        XCTAssertEqual(failures, [])
        XCTAssertEqual(items.map(\.title), ["二曲目", "一曲目"])
        XCTAssertEqual(items[1].practice, practice)
        XCTAssertEqual(PlaybackFile.volume(other.folder.appendingPathComponent(items[1].root)), 0.6)
        XCTAssertEqual(PlaybackFile.volume(other.folder.appendingPathComponent(items[0].root)), 1)
        // A different song with the same title keeps its folder; the new one gets its own.
        XCTAssertNotEqual(items[1].root, existing.lastPathComponent)
        XCTAssertEqual(Set(try other.songs().map(\.projectID)), ["a", "b", "x"])
        for item in items { XCTAssertEqual(Library.summary(of: other.folder.appendingPathComponent(item.root)).status, .ok) }

        // Importing again updates the same songs rather than copying them twice, and a
        // volume set on this phone stays when the copy brings none.
        try PlaybackFile.saveVolume(0.3, to: other.folder.appendingPathComponent(items[0].root))
        let again = try PlaylistBundle.importBundle(bundle, into: other)
        XCTAssertEqual(PlaybackFile.volume(other.folder.appendingPathComponent(items[0].root)), 0.3)
        XCTAssertEqual(again.items.map(\.root), items.map(\.root))
        XCTAssertEqual(try other.songs().count, 3)
    }

    func testImportKeepsTheSongsItCanAndNamesTheRest() throws {
        let a = try library.importSong(from: makeDesktopSong(title: "一曲目", id: "a"))
        let list = Playlist(name: "P", items: [PlaylistItem(root: a.lastPathComponent, title: "一曲目", durationSec: 0.002)])
        let (bundle, _) = try PlaylistBundle.export(list, from: library, to: temporaryFolder())
        // An entry whose folder is missing, and one that would reach outside songs/.
        let json = #"{"format":"otoutsushi.playlist","version":1,"name":"P","items":[{"root":"一曲目","title":"一曲目","duration_sec":1},{"root":"ない","title":"ない曲","duration_sec":1},{"root":"../x","title":"外","duration_sec":1}]}"#
        try Data(json.utf8).write(to: bundle.appendingPathComponent("playlist.json"))
        let result = try PlaylistBundle.importBundle(bundle, into: Library(folder: temporaryFolder().appendingPathComponent("projects")))
        XCTAssertEqual(result.items.map(\.title), ["一曲目"])
        XCTAssertEqual(result.failures.count, 1)
        XCTAssertTrue(result.failures[0].hasPrefix("ない曲："))
    }

    func testReadsABundleWrittenBeforeTheRename() throws {
        let a = try library.importSong(from: makeDesktopSong(title: "一曲目", id: "a"))
        let list = Playlist(name: "P", items: [PlaylistItem(root: a.lastPathComponent, title: "一曲目", durationSec: 0.002)])
        let (bundle, _) = try PlaylistBundle.export(list, from: library, to: temporaryFolder())
        let file = bundle.appendingPathComponent("playlist.json")
        let written = try String(contentsOf: file, encoding: .utf8)
        XCTAssertTrue(written.contains("otoutsushi.playlist"))
        try Data(written.replacingOccurrences(of: "otoutsushi.playlist", with: "audio2tab.playlist").utf8).write(to: file)
        let result = try PlaylistBundle.importBundle(bundle, into: Library(folder: temporaryFolder().appendingPathComponent("projects")))
        XCTAssertEqual(result.items.map(\.title), ["一曲目"])
        XCTAssertEqual(result.failures, [])
    }

    func testRefusesWhatIsNotABundle() throws {
        let folder = temporaryFolder()
        XCTAssertThrowsError(try PlaylistBundle.read(folder)) { XCTAssertEqual($0 as? PlaylistBundle.BundleError, .notABundle) }
        try Data(#"{"format":"otoutsushi.playlist","version":2,"name":"P","items":[]}"#.utf8).write(to: folder.appendingPathComponent("playlist.json"))
        XCTAssertThrowsError(try PlaylistBundle.read(folder)) { XCTAssertEqual($0 as? PlaylistBundle.BundleError, .newerVersion) }
        let empty = Playlist(name: "空", items: [PlaylistItem(root: "ない", title: "ない", durationSec: 1)])
        XCTAssertThrowsError(try PlaylistBundle.export(empty, from: library, to: temporaryFolder())) { XCTAssertEqual($0 as? PlaylistBundle.BundleError, .empty) }
    }

    func testImportsOnlyWhatTheSongUses() throws {
        let copy = try library.importSong(from: makeDesktopSong())
        let fm = FileManager.default
        XCTAssertTrue(fm.fileExists(atPath: copy.appendingPathComponent("analysis/run1/guitar.wav").path))
        XCTAssertFalse(fm.fileExists(atPath: copy.appendingPathComponent("practice").path))
        XCTAssertFalse(fm.fileExists(atPath: copy.appendingPathComponent("analysis/old-run").path))
        let songs = try library.songs()
        XCTAssertEqual(songs.map(\.title), ["練習曲"])
        XCTAssertEqual(songs[0].instruments, [.guitar])
        XCTAssertEqual(copy.lastPathComponent, "練習曲")
    }

    func testImportingAgainUpdatesTheSong() throws {
        try library.importSong(from: makeDesktopSong(title: "A"))
        try library.importSong(from: makeDesktopSong(title: "A（修正）"))
        try library.importSong(from: makeDesktopSong(title: "別の曲", id: "p2"))
        XCTAssertEqual(try library.songs().map(\.title).sorted(), ["A（修正）", "別の曲"])
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: library.folder.path).filter { $0.hasPrefix(".") }, [])
    }

    func testRefusesIncompleteFolders() throws {
        let root = try makeDesktopSong()
        try FileManager.default.removeItem(at: root.appendingPathComponent("analysis/run1/guitar.wav"))
        XCTAssertThrowsError(try library.importSong(from: root)) {
            XCTAssertEqual($0 as? LibraryError, .missingFile("analysis/run1/guitar.wav"))
        }
        XCTAssertThrowsError(try library.importSong(from: desktop)) { XCTAssertEqual($0 as? LibraryError, .notASong) }
        XCTAssertEqual(try library.songs(), [])
    }

    func testTrashAndRestore() throws {
        let copy = try library.importSong(from: makeDesktopSong())
        let token = try library.trash(copy)
        XCTAssertEqual(try library.songs(), [])
        XCTAssertGreaterThan(library.storage().trash, 0)
        let back = try library.restore(token)
        XCTAssertEqual(back.lastPathComponent, "練習曲")
        XCTAssertEqual(try library.songs().count, 1)
        _ = try library.trash(back)
        XCTAssertGreaterThan(library.emptyTrash(), 0)
        XCTAssertThrowsError(try library.restore(token))
    }

    func testCreatesASongFromAudio() throws {
        let root = try library.createSong(title: "録音/1") { url in
            try writeWAV(url, rate: 44100, channels: [[0, 0.5], [0, -0.25]])
        }
        XCTAssertEqual(root.lastPathComponent, "録音_1")
        let p = try ProjectFile.load(root)
        XCTAssertEqual(p.title, "録音/1")
        XCTAssertEqual(p.durationSec, 2.0 / 44100, accuracy: 1e-12)
        XCTAssertEqual(p.waveform, [0, 0.5])
        XCTAssertEqual(p.audioHash, try SHA256Digest.hex(ofFile: root.appendingPathComponent("audio/original.wav")))
        XCTAssertFalse(try library.songs()[0].analysed)
        XCTAssertThrowsError(try library.createSong(title: "無音") { try writeWAV($0, channels: [[0, 0]]) })
    }

    func testNewSongTitleFitsTheDesktopLimitInCodePoints() throws {
        // pydantic's max_length counts code points; a decomposed (NFD) Japanese name or
        // an emoji family counts far fewer Characters than that.
        let decomposed = String(repeating: "\u{30AB}\u{3099}", count: 150)
        let family = String(repeating: "👨‍👩‍👧‍👦", count: 30)
        for title in [decomposed, family] {
            let root = try library.createSong(title: title) { try writeWAV($0, rate: 44100, channels: [[0, 0.5]]) }
            let saved = try ProjectFile.load(root).title
            XCTAssertLessThanOrEqual(saved.unicodeScalars.count, 200)
            XCTAssertTrue(title.unicodeScalars.starts(with: saved.unicodeScalars))
        }
        var p = Project(title: decomposed, durationSec: 1)
        XCTAssertThrowsError(try ProjectFile.validate(p))
        p.title = String(repeating: "a", count: 200)
        XCTAssertNoThrow(try ProjectFile.validate(p))
    }

    func testCleaningUpKeepsAnImportInProgress() throws {
        // Pull to refresh lists the library, which removes what stopped imports left.
        try FileManager.default.createDirectory(at: library.folder.appendingPathComponent(".importing-stale"), withIntermediateDirectories: true)
        let root = try library.createSong(title: "取り込み中") { url in
            try writeWAV(url, rate: 44100, channels: [[0, 0.5]])
            library.collectImports()
        }
        XCTAssertEqual(try ProjectFile.load(root).title, "取り込み中")
        XCTAssertFalse(FileManager.default.fileExists(atPath: library.folder.appendingPathComponent(".importing-stale").path))
        library.collectImports()
        XCTAssertEqual(try FileManager.default.contentsOfDirectory(atPath: library.folder.path).filter { $0.hasPrefix(".") }, [])
    }

    func testAPartialCopyNeverReplacesTheSong() throws {
        let first = try library.importSong(from: makeDesktopSong(title: "A"))
        let source = try makeDesktopSong(title: "A（修正）")
        // A folder that vanishes while files are copied into it must fail the import.
        var removed = false
        library.copyHook = { [library] in
            guard !removed else { return }
            removed = true
            for name in try FileManager.default.contentsOfDirectory(atPath: library!.folder.path) where name.hasPrefix(".importing-") {
                try FileManager.default.removeItem(at: library!.folder.appendingPathComponent(name))
            }
        }
        XCTAssertThrowsError(try library.importSong(from: source))
        library.copyHook = nil
        XCTAssertEqual(try ProjectFile.load(first).title, "A")
    }

    func testArrangesSongs() {
        let a = SongSummary(root: URL(fileURLWithPath: "/a"), projectID: "a", title: "b曲", durationSec: 30, instruments: [.bass], modified: Date(timeIntervalSince1970: 1), status: .ok)
        let b = SongSummary(root: URL(fileURLWithPath: "/b"), projectID: "b", title: "A曲", durationSec: 10, instruments: [], modified: Date(timeIntervalSince1970: 2), status: .ok)
        XCTAssertEqual(Library.arrange([a, b], sort: .newest, filter: .all, query: "").map(\.title), ["A曲", "b曲"])
        XCTAssertEqual(Library.arrange([a, b], sort: .title, filter: .all, query: "").map(\.title), ["A曲", "b曲"])
        XCTAssertEqual(Library.arrange([a, b], sort: .length, filter: .all, query: "").map(\.title), ["A曲", "b曲"])
        XCTAssertEqual(Library.arrange([a, b], sort: .newest, filter: .instrument(.bass), query: "").map(\.title), ["b曲"])
        XCTAssertEqual(Library.arrange([a, b], sort: .newest, filter: .unanalysed, query: "").map(\.title), ["A曲"])
        XCTAssertEqual(Library.arrange([a, b], sort: .newest, filter: .all, query: "B").map(\.title), ["b曲"])
    }
}

/// With OTOUTSUSHI_EXPORT_DIR set, writes songs as the phone saves them, for
/// ios/scripts/check_desktop_reads.py to validate with the desktop's own model.
final class DesktopCompatibilityExport: XCTestCase {
    func testWritesSongsForTheDesktopCheck() throws {
        guard let dir = ProcessInfo.processInfo.environment["OTOUTSUSHI_EXPORT_DIR"] else { throw XCTSkip("OTOUTSUSHI_EXPORT_DIR not set") }
        let folder = URL(fileURLWithPath: dir)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let library = Library(folder: folder)
        try library.createSong(title: "電話で取り込んだ曲") { try writeWAV($0, rate: 44100, channels: [[0, 0.5, 0.25], [0, -0.5, 0.1]]) }
        // Titles at the desktop's 200 code point limit, which Characters undercount.
        for title in [String(repeating: "\u{30AB}\u{3099}", count: 150), String(repeating: "👨‍👩‍👧‍👦", count: 30)] {
            try library.createSong(title: title) { try writeWAV($0, rate: 44100, channels: [[0, 0.5]]) }
        }
        for c in TextExportParityTests.cases.prefix(20) {
            let root = folder.appendingPathComponent("fixture-\(c.seed)")
            try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
            try ProjectFile.save(c.project, to: root)
        }
    }
}

final class SampleSongTests: XCTestCase {
    func testSampleSongOpensAndMixesBackToTheOriginal() throws {
        let library = Library(folder: temporaryFolder())
        let written = try SampleSong.write(into: library)
        // Added again, the sample is not copied twice and the same folder comes back to open.
        let again = try SampleSong.write(into: library)
        let songs = try library.songs()
        XCTAssertEqual(songs.map(\.title), [SampleSong.title])
        let root = songs[0].root
        XCTAssertEqual(written.standardizedFileURL, root.standardizedFileURL)
        XCTAssertEqual(again.standardizedFileURL, root.standardizedFileURL)
        XCTAssertEqual(songs[0].projectID, SampleSong.projectID)
        let p = try ProjectFile.load(root)
        XCTAssertEqual(p.tracks.map(\.instrument), [.guitar, .bass])
        let original = try WAVFile(url: root.appendingPathComponent(p.audio))
        let stems = try MixerChannel.channels(p).map { MixRenderer.Source(file: try WAVFile(url: root.appendingPathComponent($0.path)), offsetFrames: 0) }
        let renderer = try MixRenderer(original: original, stems: stems, durationSec: p.durationSec)
        // Guitar muted: the original minus the guitar part is the bass and the clicks.
        var state = MixerState()
        state.muted = ["guitar"]
        let g = MixerChannel.renderGains(MixerChannel.channels(p), state)
        renderer.setGains(original: g.original, stems: g.stems)
        renderer.play()
        let (l, _) = renderer.pull(4000)
        var expected = [Float](repeating: 0, count: 4000), scratch = [Float](repeating: 0, count: 4000)
        stems[1].file.mix(start: 0, count: 4000, gain: 1, left: &expected, right: &scratch)
        var guitar = [Float](repeating: 0, count: 4000)
        stems[0].file.mix(start: 0, count: 4000, gain: 1, left: &guitar, right: &scratch)
        var all = [Float](repeating: 0, count: 4000)
        original.mix(start: 0, count: 4000, gain: 1, left: &all, right: &scratch)
        for i in 0..<4000 { XCTAssertEqual(l[i], all[i] - guitar[i], accuracy: 1e-6) }
        XCTAssertGreaterThan(expected.map(abs).max()!, 0.1)
        // Its chord sheet and TAB export like any desktop song.
        XCTAssertTrue(TextExport.chordSheet(p).contains("[サビ]"))
        XCTAssertTrue(try TextExport.asciiTab(p, track: p.tracks[0]).contains("e|3"))
    }
}

extension DesktopCompatibilityExport {
    func testWritesTheSampleSongForTheDesktopCheck() throws {
        guard let dir = ProcessInfo.processInfo.environment["OTOUTSUSHI_EXPORT_DIR"] else { throw XCTSkip("OTOUTSUSHI_EXPORT_DIR not set") }
        try SampleSong.write(into: Library(folder: URL(fileURLWithPath: dir)))
    }
}
