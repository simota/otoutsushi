import XCTest

/// The main practice flow on the sample song, in a library of its own
/// (`-uiTestLibrary`), so the user's songs are never touched.
final class OtoutsushiUITests: XCTestCase {
    var app: XCUIApplication!

    override func setUpWithError() throws {
        continueAfterFailure = false
        app = XCUIApplication()
        // The sample's one-time practice hint stays out of the way of the other flows.
        app.launchArguments = ["-uiTestLibrary", "-sampleHintSeen", "YES"]
        app.launch()
    }

    func testFirstRunOpensTheSampleToPractiseWith() {
        app.terminate()
        app.launchArguments = ["-uiTestLibrary", "-uiTestEmptyLibrary", "-sampleHintSeen", "NO"]
        app.launch()
        let trySample = app.buttons["trySample"]
        XCTAssertTrue(trySample.waitForExistence(timeout: 15))
        trySample.tap()
        XCTAssertTrue(app.buttons["playPause"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.staticTexts["sampleHint"].exists)
        app.buttons["sampleHintMixer"].tap()
        XCTAssertTrue(app.buttons["ギターをミュート"].waitForExistence(timeout: 5))
    }

    func openSample() {
        let row = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "サンプル曲")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15))
        row.tap()
        XCTAssertTrue(app.buttons["playPause"].waitForExistence(timeout: 15))
    }

    func testLibraryListsTheSampleSong() {
        let row = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "サンプル曲")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15))
        XCTAssertTrue(row.label.contains("ギター・ベース"))
        XCTAssertTrue(app.buttons["import"].exists)
    }

    func testPlaysAndShowsTheCurrentChord() {
        openSample()
        let g = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "現在のコード：G")).firstMatch
        XCTAssertTrue(g.waitForExistence(timeout: 5))
        app.buttons["playPause"].tap()
        XCTAssertEqual(app.buttons["playPause"].label, "一時停止")
        // Two seconds in, the second bar's chord is playing.
        let em = app.descendants(matching: .any).matching(NSPredicate(format: "label == %@", "現在のコード：Em")).firstMatch
        XCTAssertTrue(em.waitForExistence(timeout: 6))
        app.buttons["playPause"].tap()
        XCTAssertEqual(app.buttons["playPause"].label, "再生")
    }

    func testSwitchesBetweenChordSheetLyricsAndTAB() {
        openSample()
        let tabs = app.segmentedControls["songTabs"]
        tabs.buttons["コード譜"].tap()
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label BEGINSWITH %@", "1小節、G")).firstMatch.waitForExistence(timeout: 5))
        tabs.buttons["歌詞"].tap()
        XCTAssertTrue(app.staticTexts["ゆっくり 弾いてみよう"].waitForExistence(timeout: 5))
        tabs.buttons["TAB"].tap()
        XCTAssertTrue(app.descendants(matching: .any).matching(NSPredicate(format: "label CONTAINS %@", "TAB譜")).firstMatch.waitForExistence(timeout: 5))
        tabs.buttons["プレイヤー"].tap()
    }

    func testMixerMutesAPart() {
        openSample()
        app.buttons["mixer"].tap()
        let mute = app.buttons["ギターをミュート"]
        XCTAssertTrue(mute.waitForExistence(timeout: 5))
        mute.tap()
        XCTAssertEqual(mute.value as? String, "オン")
        XCTAssertTrue(app.staticTexts["その他"].exists)
        app.buttons["閉じる"].tap()
    }

    func testExportMenuOffersTheTextFormats() {
        openSample()
        app.buttons["export"].tap()
        XCTAssertTrue(app.buttons["コード譜・歌詞 (.txt)"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["ChordPro (.cho)"].exists)
        XCTAssertTrue(app.buttons["歌詞 (.lrc)"].exists)
    }

    func testPlaysAPlaylist() {
        let row = app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "サンプル曲")).firstMatch
        XCTAssertTrue(row.waitForExistence(timeout: 15))
        row.press(forDuration: 1)
        app.buttons["プレイリストに追加"].tap()
        app.buttons["新しいプレイリスト"].tap()
        XCTAssertTrue(app.navigationBars["新しいプレイリスト"].waitForExistence(timeout: 5))
        app.buttons["playPlaylist"].tap()
        XCTAssertTrue(app.buttons["setlist"].waitForExistence(timeout: 15))
        let pause = app.buttons.matching(NSPredicate(format: "identifier == %@ AND label == %@", "playPause", "一時停止")).firstMatch
        XCTAssertTrue(pause.waitForExistence(timeout: 15))
        XCTAssertFalse(app.buttons["次の曲"].isEnabled)
        app.buttons["playPause"].tap()
        app.buttons["setlist"].tap()
        XCTAssertTrue(app.switches["最後の曲の後、最初から繰り返す"].waitForExistence(timeout: 5))
        XCTAssertTrue(app.buttons["この曲の設定を保存"].exists)
        app.buttons["閉じる"].tap()
    }

    func testLaunchPerformance() {
        measure(metrics: [XCTApplicationLaunchMetric()]) {
            XCUIApplication().launch()
        }
    }
}
