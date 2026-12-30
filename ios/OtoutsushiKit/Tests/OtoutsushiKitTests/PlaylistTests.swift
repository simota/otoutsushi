import XCTest
@testable import OtoutsushiKit

/// Ported from src/playlists.test.ts.
final class PlaylistTests: XCTestCase {
    let first = PlaylistItem(root: "first", title: "First", durationSec: 42)
    let second = PlaylistItem(root: "second", title: "Second", durationSec: 38)
    let third = PlaylistItem(root: "third", title: "Third", durationSec: 1)
    var list: Playlist { Playlist(id: "p", name: "P", items: [first, second, third]) }
    let good = PracticeSettings(
        mixer: PracticeMixer(muted: ["vocals"], solo: nil, volumes: ["guitar": 0.5]),
        gap: PracticeGap(seconds: 3, countIn: true))
    let goodJSON = #"{"mixer":{"muted":["vocals"],"solo":null,"volumes":{"guitar":0.5}},"gap":{"seconds":3,"countIn":true}}"#

    func read(_ json: String) -> [Playlist] { PlaylistFile.decode(Data(json.utf8)) }

    func testKeepsASongOnceAndRemovesIt() {
        let list = Playlist(id: "one", name: "Practice").adding(first).adding(second)
        XCTAssertEqual(list.adding(first), list)
        XCTAssertEqual(list.items, [first, second])
        XCTAssertEqual(list.removing("first").items, [second])
        XCTAssertEqual(list.items, [first, second])
    }

    func testAdvancesOnlyFromASongInTheList() {
        let list = Playlist(id: "one", name: "Practice", items: [first, second])
        XCTAssertEqual(list.adjacent(first.root, 1), second)
        XCTAssertEqual(list.adjacent(second.root, -1), first)
        XCTAssertNil(list.adjacent(second.root, 1))
        XCTAssertNil(list.adjacent("other", 1))
    }

    func testPassesOverMissingSongs() {
        let missing: Set = [second.root]
        XCTAssertEqual(list.adjacent(first.root, 1, missing: missing), third)
        XCTAssertEqual(list.adjacent(third.root, -1, missing: missing), first)
        XCTAssertNil(list.adjacent(third.root, 1, missing: missing))
    }

    func testNumbersANewName() {
        XCTAssertEqual(Playlist.newName([]), "新しいプレイリスト")
        XCTAssertEqual(Playlist.newName([Playlist(name: "新しいプレイリスト"), Playlist(name: "新しいプレイリスト 2")]), "新しいプレイリスト 3")
    }

    func testDropsOnlyADamagedSetting() {
        let damaged = [
            #"{"mixer":{"muted":["vocals"],"solo":null,"volumes":{}},"gap":{"seconds":99,"countIn":true}}"#,
            #"{"mixer":{"muted":["vocals"],"solo":null,"volumes":{}},"gap":{"seconds":-1,"countIn":true}}"#,
            #"{"mixer":{"muted":["vocals"],"solo":null,"volumes":{}},"gap":{"seconds":1.5,"countIn":true}}"#,
            #"{"mixer":{"muted":[],"solo":null,"volumes":{"guitar":2}},"gap":{"seconds":3,"countIn":true}}"#,
            #"{"mixer":{"muted":"vocals","solo":null,"volumes":{}},"gap":{"seconds":3,"countIn":true}}"#,
            #"{"mixer":{"muted":["track-123"],"solo":null,"volumes":{}},"gap":{"seconds":3,"countIn":true}}"#,
            #"{"mixer":{"muted":[],"solo":null,"volumes":{}},"gap":{"seconds":3,"countIn":"yes"}}"#,
            #"{"mixer":{"muted":[],"solo":null,"volumes":{}},"gap":{"seconds":3,"countIn":1}}"#,
            #"{"mixer":{"muted":[],"solo":null,"volumes":{}},"gap":{"seconds":true,"countIn":true}}"#,
            #"{"mixer":{"muted":[],"volumes":{}},"gap":{"seconds":3,"countIn":true}}"#,
        ]
        for practice in damaged {
            let lists = read(#"[{"id":"one","name":"Live","items":[{"root":"first","title":"First","duration_sec":42,"practice":\#(practice)},{"root":"second","title":"Second","duration_sec":38,"practice":\#(goodJSON)}]}]"#)
            XCTAssertEqual(lists.first?.items.map(\.root), ["first", "second"], practice)
            XCTAssertNil(lists.first?.items[0].practice, practice)
            XCTAssertEqual(lists.first?.items[1].practice, good, practice)
        }
    }

    func testDropsOnlyADamagedSong() {
        for damaged in [
            #"{"root":"bad","title":null,"duration_sec":1}"#,
            #"{"root":"bad","title":"Bad","duration_sec":null}"#,
            #"{"root":"","title":"Bad","duration_sec":1}"#,
            #""bad""#,
        ] {
            let lists = read(#"[{"id":"one","name":"Live","items":[{"root":"first","title":"First","duration_sec":42,"practice":\#(goodJSON)},\#(damaged),{"root":"second","title":"Second","duration_sec":38}]}]"#)
            XCTAssertEqual(lists.count, 1, damaged)
            var saved = first
            saved.practice = good
            XCTAssertEqual(lists.first?.items, [saved, second], damaged)
        }
    }

    func testDropsOnlyADamagedList() {
        let lists = read(#"[{"id":"","name":"x","items":[]},{"id":"a","name":"","items":[]},{"id":"b","name":"B"},"x",{"id":"c","name":"C","items":[]}]"#)
        XCTAssertEqual(lists.map(\.id), ["c"])
        XCTAssertEqual(read("not json"), [])
        XCTAssertEqual(read(#"{"id":"c"}"#), [])
    }

    func testKeepsASongOnceWhenRead() {
        let lists = read(#"[{"id":"one","name":"Live","items":[{"root":"first","title":"First","duration_sec":42},{"root":"second","title":"Second","duration_sec":38},{"root":"first","title":"First","duration_sec":42}]}]"#)
        XCTAssertEqual(lists.first?.items, [first, second])
    }

    func testWritesWhatItReads() throws {
        let saved = Playlist(id: "one", name: "Live", items: [first, second]).settingPractice("second", good)
        let data = try PlaylistFile.encode([saved])
        XCTAssertEqual(PlaylistFile.decode(data), [saved])
        let text = String(decoding: data, as: UTF8.self)
        XCTAssertTrue(text.contains(#""solo":null"#))
        XCTAssertFalse(String(decoding: try PlaylistFile.encode([Playlist(id: "one", name: "Live", items: [first])]), as: UTF8.self).contains("practice"))
    }

    func testSavesToAFile() throws {
        let url = temporaryFolder().appendingPathComponent("nested/playlists.json")
        XCTAssertEqual(PlaylistFile.load(url), [])
        try PlaylistFile.save([list], to: url)
        XCTAssertEqual(PlaylistFile.load(url), [list])
    }

    func testSavesAndClearsOneSongsSettings() {
        let list = Playlist(id: "one", name: "Live", items: [first, second])
        let saved = list.settingPractice(second.root, good)
        XCTAssertEqual(saved.items[1].practice, good)
        XCTAssertEqual(saved.items[0], first)
        XCTAssertNil(saved.settingPractice(second.root, nil).items[1].practice)
    }

    func testKeysAMixerByInstrument() {
        let tracks = [Track(id: "g1", name: "G1", instrument: .guitar), Track(id: "g2", name: "G2", instrument: .guitar), Track(id: "v", name: "V", instrument: .vocals)]
        let chorus = ExtraStem(id: "x1", name: "コーラス", stem: "stems/x1.wav")
        var state = MixerState()
        state.muted = ["g2", "v", "x1", "other"]
        state.solo = "g2"
        state.volumes = ["g1": 0.5, "g2": 0.2, "v": 1]
        XCTAssertEqual(
            Practice.capture(state, tracks: tracks, extras: [chorus]),
            PracticeMixer(muted: ["vocals", "stem:コーラス", "other"], solo: "guitar", volumes: ["guitar": 0.5]))
    }

    func testAppliesToEveryPartOfAnInstrument() {
        let tracks = [Track(id: "a", name: "A", instrument: .guitar), Track(id: "b", name: "B", instrument: .guitar), Track(id: "c", name: "C", instrument: .vocals)]
        let chorus = ExtraStem(id: "x1", name: "コーラス", stem: "stems/x1.wav")
        let state = Practice.apply(
            PracticeMixer(muted: ["vocals", "bass", "stem:コーラス", "other"], solo: "guitar", volumes: ["guitar": 0.5, "drums": 0.3]),
            tracks: tracks, extras: [chorus])
        XCTAssertEqual(state.muted, ["c", "x1", "other"])
        XCTAssertEqual(state.solo, "a")
        XCTAssertEqual(state.volumes, ["a": 0.5, "b": 0.5])
    }

    func testSummarisesSettings() {
        XCTAssertEqual(
            Practice.summary(PracticeSettings(mixer: PracticeMixer(muted: ["vocals"]), gap: PracticeGap(seconds: 3, countIn: true))),
            "ボーカル ミュート · 間 3秒 · カウントイン")
        XCTAssertEqual(Practice.summary(PracticeSettings(mixer: PracticeMixer(), gap: PracticeGap())), "既定の設定")
    }

    func testFindsTheFirstOrLastPlayableSong() {
        XCTAssertEqual(list.firstPlayable(), first)
        XCTAssertEqual(list.firstPlayable(fromEnd: true), third)
        XCTAssertEqual(list.firstPlayable(missing: [first.root]), second)
        XCTAssertEqual(list.firstPlayable(fromEnd: true, missing: [third.root]), second)
        XCTAssertNil(list.firstPlayable(missing: Set(list.items.map(\.root))))
    }

    func testStepsAndWrapsOnlyWhileLooping() {
        XCTAssertEqual(list.step(second.root, 1, loop: false), third)
        XCTAssertNil(list.step(third.root, 1, loop: false))
        XCTAssertEqual(list.step(third.root, 1, loop: true), first)
        XCTAssertNil(list.step(first.root, -1, loop: false))
        XCTAssertEqual(list.step(first.root, -1, loop: true), third)
        XCTAssertEqual(list.step(third.root, 1, loop: true, missing: [first.root]), second)
        XCTAssertEqual(list.step(second.root, 1, loop: true, missing: [first.root, third.root]), second)
        XCTAssertNil(list.step("other", 1, loop: true))
        XCTAssertNil(list.step(nil, 1, loop: true))
    }
}

final class PlaybackFileTests: XCTestCase {
    func testASongPlaysAtFullVolumeUntilOneIsSaved() throws {
        let root = temporaryFolder()
        XCTAssertEqual(PlaybackFile.volume(root), 1)
        try PlaybackFile.saveVolume(0.4, to: root)
        XCTAssertEqual(PlaybackFile.volume(root), 0.4)
        for content in ["", "[]", #"{"volume":"0.5"}"#, #"{"volume":2}"#] {
            try Data(content.utf8).write(to: root.appendingPathComponent(PlaybackFile.name))
            XCTAssertEqual(PlaybackFile.volume(root), 1, content)
        }
        // As the desktop writes it (storage.py).
        try Data(#"{"volume": 0.6}"#.utf8).write(to: root.appendingPathComponent(PlaybackFile.name))
        XCTAssertEqual(PlaybackFile.volume(root), 0.6)
    }
}

final class NormalizeSettingTests: XCTestCase {
    func testKeepsTheSettingOnlyWhenItIsOn() throws {
        let json = #"[{"id":"a","name":"A","items":[],"normalize":true},{"id":"b","name":"B","items":[],"normalize":"yes"},{"id":"c","name":"C","items":[]}]"#
        let lists = PlaylistFile.decode(Data(json.utf8))
        XCTAssertEqual(lists.map(\.normalize), [true, false, false])
        // Written as the desktop writes it: only when on.
        let written = String(decoding: try PlaylistFile.encode(lists), as: UTF8.self)
        XCTAssertEqual(written.components(separatedBy: "normalize").count, 2)
        XCTAssertEqual(PlaylistFile.decode(try PlaylistFile.encode(lists)), lists)
    }
}
