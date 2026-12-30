import Foundation
@testable import OtoutsushiKit

/// 4/4 at 120 BPM from 0 s: a bar is 2 s.
func song(duration: Double = 10, pickup: Int = 0, firstBeat: Double = 0, tempo: [TempoPoint] = [TempoPoint(tick: 0, bpm: 120)]) -> Project {
    var p = Project(title: "Song", durationSec: duration)
    p.pickupTicks = pickup
    p.firstBeatSec = firstBeat
    p.tempoMap = tempo
    return p
}

func temporaryFolder() -> URL {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("otoutsushi-\(UUID().uuidString)")
    try! FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}

/// Writes float WAV with the samples per channel given, interleaving them.
func writeWAV(_ url: URL, rate: Int = 1000, channels: [[Float]]) throws {
    try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    let w = try WAVWriter(url: url, sampleRate: rate, channels: channels.count)
    var interleaved: [Float] = []
    for i in 0..<channels[0].count { for c in channels { interleaved.append(c[i]) } }
    try w.write(interleaved: interleaved)
    try w.close()
}

extension MixRenderer {
    /// Renders `count` frames and returns (left, right).
    func pull(_ count: Int) -> ([Float], [Float]) {
        var l = [Float](repeating: 9, count: count), r = [Float](repeating: 9, count: count)
        l.withUnsafeMutableBufferPointer { lp in
            r.withUnsafeMutableBufferPointer { rp in render(left: lp.baseAddress!, right: rp.baseAddress!, count: count) }
        }
        return (l, r)
    }
}
