import XCTest
@testable import OtoutsushiKit

/// The same cases as tests/test_loudness.py, so both apps read a song alike.
final class LoudnessTests: XCTestCase {
    func testTheFilterIsTheStandardsAt48k() {
        let stages = Loudness.kWeighting(rate: 48000)
        zip(stages[0].b, [1.53512485958697, -2.69169618940638, 1.19839281085285]).forEach { XCTAssertEqual($0, $1, accuracy: 1e-9) }
        zip(stages[0].a, [1, -1.69065929318241, 0.73248077421585]).forEach { XCTAssertEqual($0, $1, accuracy: 1e-9) }
        XCTAssertEqual(stages[1].b, [1, -2, 1])
        zip(stages[1].a, [1, -1.99004745483398, 0.99007225036621]).forEach { XCTAssertEqual($0, $1, accuracy: 1e-9) }
    }

    func sine(_ amplitude: Float, seconds: Double = 5, rate: Int = 48000, channels: Int = 1, silence: Double = 0) throws -> WAVFile {
        let frames = Int(seconds * Double(rate)), quiet = Int(silence * Double(rate))
        var samples: [Float] = []
        samples.reserveCapacity((frames + quiet) * channels)
        for i in 0..<(frames + quiet) {
            let v = i < frames ? amplitude * Float(sin(2 * Double.pi * 997 * Double(i) / Double(rate))) : 0
            for _ in 0..<channels { samples.append(v) }
        }
        var data = WAVWriter.header(sampleRate: rate, channels: channels, frames: frames + quiet)
        for s in samples { var v = s.bitPattern.littleEndian; withUnsafeBytes(of: &v) { data.append(contentsOf: $0) } }
        return try WAVFile(data: data)
    }

    func testAFullScaleToneInOneChannelReadsMinusThree() throws {
        for rate in [44100, 48000] {
            XCTAssertEqual(Loudness.integrated(try sine(1, rate: rate)).lufs!, -3.01, accuracy: 0.05)
            let two = Loudness.integrated(try sine(0.1, rate: rate, channels: 2))
            XCTAssertEqual(two.lufs!, -20, accuracy: 0.05)
            XCTAssertEqual(two.peak, 0.1, accuracy: 1e-3)
        }
    }

    func testSilenceAndQuietPassagesAreLeftOut() throws {
        XCTAssertNil(Loudness.integrated(try sine(0, seconds: 2)).lufs)
        XCTAssertNil(Loudness.integrated(try sine(1, seconds: 0.3)).lufs)
        let tone = Loudness.integrated(try sine(0.5)).lufs!
        XCTAssertEqual(Loudness.integrated(try sine(0.5, silence: 10)).lufs!, tone, accuracy: 0.2)
    }

    func testTheCorrectionBringsSongsToTheTargetWithoutClipping() {
        func m(_ lufs: Double?, _ peak: Double) -> Loudness.Measurement { .init(lufs: lufs, peak: peak, audio: "a", size: 1) }
        XCTAssertEqual(Loudness.correction(m(Loudness.target, 1)), 1, accuracy: 1e-9)
        XCTAssertEqual(Loudness.correction(m(Loudness.target + 6, 1)), 0.501, accuracy: 0.001)
        XCTAssertEqual(Loudness.correction(m(Loudness.target - 6, 0.8)), 1.25, accuracy: 1e-9)
        XCTAssertEqual(Loudness.correction(m(Loudness.target - 30, 0.01)), Loudness.maxBoost)
        XCTAssertEqual(Loudness.correction(m(nil, 0)), 1)
    }

    func testReadsTheMeasurementTheDesktopKeeps() throws {
        let root = temporaryFolder()
        try Data(#"{"volume": 0.5, "loudness": {"lufs": -9.5, "peak": 0.98, "audio": "audio/original.wav", "size": 1234}}"#.utf8)
            .write(to: root.appendingPathComponent(PlaybackFile.name))
        XCTAssertEqual(PlaybackFile.loudness(root), .init(lufs: -9.5, peak: 0.98, audio: "audio/original.wav", size: 1234))
        // Setting the volume keeps the measurement, and the other way round.
        try PlaybackFile.saveVolume(0.7, to: root)
        XCTAssertEqual(PlaybackFile.loudness(root)?.lufs, -9.5)
        try PlaybackFile.saveLoudness(.init(lufs: nil, peak: 0, audio: "a", size: 1), to: root)
        XCTAssertEqual(PlaybackFile.volume(root), 0.7)
        XCTAssertEqual(PlaybackFile.loudness(root)?.lufs, nil)
        XCTAssertEqual(PlaybackFile.loudness(root)?.audio, "a")
    }
}
