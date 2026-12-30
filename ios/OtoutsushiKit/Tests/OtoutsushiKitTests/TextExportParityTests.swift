import Foundation
import XCTest
@testable import OtoutsushiKit

/// Every text export matches the desktop's otoutsushi/text.py byte for byte on random
/// songs (ios/scripts/generate_fixtures.py writes the songs and the Python output).
final class TextExportParityTests: XCTestCase {
    struct Case: Decodable {
        struct Sheet: Decodable { let offset: Int; let caption: String; let degree: Bool; let text: String }
        struct Pro: Decodable { let offset: Int; let capo: Int; let caption: String; let transpose: Int; let text: String }
        struct Tab: Decodable { let track: String; let text: String }
        struct Outputs: Decodable {
            let chord_sheet: [Sheet]
            let chordpro: [Pro]
            let lrc: String?
            let tabs: [Tab]
        }
        let seed: Int
        let project: Project
        let outputs: Outputs
    }

    static let cases: [Case] = {
        let url = Bundle.module.url(forResource: "text_exports", withExtension: "json", subdirectory: "Fixtures")!
        return try! JSONDecoder().decode([Case].self, from: Data(contentsOf: url))
    }()

    func testFixturesCoverTheFeatures() {
        let cases = Self.cases
        XCTAssertGreaterThanOrEqual(cases.count, 50)
        XCTAssertTrue(cases.contains { !$0.project.lyrics.isEmpty })
        XCTAssertTrue(cases.contains { $0.project.pickupTicks > 0 })
        XCTAssertTrue(cases.contains { $0.project.tempoMap.count > 1 })
        XCTAssertTrue(cases.contains { $0.project.tracks.contains { $0.instrument == .drums && !$0.notes.isEmpty } })
        XCTAssertTrue(cases.contains { $0.project.tracks.contains { $0.notes.contains(where: \.hasTechnique) } })
    }

    func testChordSheetMatchesDesktop() {
        for c in Self.cases {
            for v in c.outputs.chord_sheet {
                let text = TextExport.chordSheet(c.project, offset: v.offset, caption: v.caption, degree: v.degree)
                XCTAssertEqual(Array(text.utf8), Array(v.text.utf8), "seed \(c.seed) offset \(v.offset) degree \(v.degree)\n\(firstDifference(text, v.text))")
            }
        }
    }

    func testChordProMatchesDesktop() {
        for c in Self.cases {
            for v in c.outputs.chordpro {
                let text = TextExport.chordPro(c.project, offset: v.offset, capo: v.capo, caption: v.caption, transpose: v.transpose)
                XCTAssertEqual(Array(text.utf8), Array(v.text.utf8), "seed \(c.seed) offset \(v.offset)\n\(firstDifference(text, v.text))")
            }
        }
    }

    func testLRCMatchesDesktop() throws {
        for c in Self.cases {
            if let expected = c.outputs.lrc {
                XCTAssertEqual(Array(try TextExport.lrc(c.project).utf8), Array(expected.utf8), "seed \(c.seed)")
            } else {
                XCTAssertThrowsError(try TextExport.lrc(c.project))
            }
        }
    }

    func testTabsMatchDesktop() throws {
        for c in Self.cases {
            for v in c.outputs.tabs {
                let track = try XCTUnwrap(c.project.tracks.first { $0.id == v.track })
                let text = track.instrument == .drums
                    ? try TextExport.drumTab(c.project, track: track)
                    : try TextExport.asciiTab(c.project, track: track)
                XCTAssertEqual(Array(text.utf8), Array(v.text.utf8), "seed \(c.seed) \(track.instrument)\n\(firstDifference(text, v.text))")
            }
        }
    }

    // Bytes, not Strings: String equality is canonical equivalence, so an NFD export
    // would equal the desktop's NFC one.
    func firstDifference(_ a: String, _ b: String) -> String {
        let x = a.components(separatedBy: "\n"), y = b.components(separatedBy: "\n")
        for i in 0..<max(x.count, y.count) where (i < x.count ? x[i] : nil) != (i < y.count ? y[i] : nil) {
            return "line \(i)\n swift:  \(i < x.count ? x[i] : "<none>")\n python: \(i < y.count ? y[i] : "<none>")"
        }
        return ""
    }
}
