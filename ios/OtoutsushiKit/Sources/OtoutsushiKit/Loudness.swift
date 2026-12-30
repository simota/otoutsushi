import Foundation

/// How loud a song's recording is, to play a playlist's songs at an even level.
///
/// Integrated loudness as ITU-R BS.1770 measures it: K-weighting, 400 ms blocks every
/// 100 ms, an absolute gate at -70 LUFS and a relative one 10 LU below. The desktop
/// measures the same way (otoutsushi/loudness.py), so a song measured on either reads alike.
public enum Loudness {
    /// The level a playlist's songs are brought to: that of the streaming services.
    public static let target = -14.0
    /// A quiet song is raised no further than its peaks allow, and at most this much.
    public static let maxBoost = 4.0

    public struct Measurement: Equatable, Sendable {
        /// Nil when the recording is too short or too quiet to measure.
        public var lufs: Double?
        /// The largest sample, 1 at full scale.
        public var peak: Double
        /// The recording measured, told by its path and size.
        public var audio: String
        public var size: Int
    }

    /// The gain that brings a song to the target level, without clipping its peaks.
    public static func correction(_ m: Measurement) -> Double {
        guard let lufs = m.lufs else { return 1 }
        var gain = pow(10, (target - lufs) / 20)
        if gain > 1 { gain = min(gain, maxBoost, m.peak > 0 ? 1 / m.peak : maxBoost) }
        return gain
    }

    /// The song's measurement: the one kept with it while its recording is unchanged,
    /// otherwise measured now and kept.
    public static func measure(_ root: URL) throws -> Measurement {
        let project = try ProjectFile.load(root)
        let url = try ProjectFile.asset(root, project.audio)
        let size = (try FileManager.default.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.intValue ?? -1
        if let saved = PlaybackFile.loudness(root), saved.audio == project.audio, saved.size == size { return saved }
        let (lufs, peak) = integrated(try WAVFile(url: url))
        let m = Measurement(
            lufs: lufs.map { ($0 * 100).rounded() / 100 },
            peak: (peak * 100_000).rounded() / 100_000,
            audio: project.audio,
            size: size
        )
        // Unkept, it is measured again next time.
        try? PlaybackFile.saveLoudness(m, to: root)
        return m
    }

    /// The two biquads of the K-weighting filter at `rate`, as (b, a) with a[0] = 1.
    /// Designed as libebur128 does, which gives the standard's coefficients at 48 kHz.
    static func kWeighting(rate: Double) -> [(b: [Double], a: [Double])] {
        // A high shelf of about +4 dB above 1.5 kHz: the head's effect on what is heard.
        var k = tan(Double.pi * 1681.974450955533 / rate)
        var q = 0.7071752369554196
        let vh = pow(10, 3.999843853973347 / 20)
        let vb = pow(vh, 0.4996667741545416)
        var a0 = 1 + k / q + k * k
        let shelf = (
            b: [(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0],
            a: [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]
        )
        // A high pass at about 38 Hz.
        k = tan(Double.pi * 38.13547087602444 / rate)
        q = 0.5003270373238773
        a0 = 1 + k / q + k * k
        let highPass = (b: [1.0, -2, 1], a: [1, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0])
        return [shelf, highPass]
    }

    /// The loudness in LUFS of the file's first two channels, and its sample peak.
    static func integrated(_ file: WAVFile) -> (lufs: Double?, peak: Double) {
        let stages = kWeighting(rate: Double(file.sampleRate))
        let channels = min(file.channels, 2)
        let step = Int((0.1 * Double(file.sampleRate)).rounded())
        // Direct form II transposed, two state values per stage and channel.
        var state = [Double](repeating: 0, count: stages.count * 2 * channels)
        // The power of each 100 ms step; a block is four of them.
        var steps: [Double] = []
        var sum = 0.0, filled = 0, peak: Float = 0
        let chunk = 65_536
        var left = [Float](repeating: 0, count: chunk), right = [Float](repeating: 0, count: chunk)
        var start = 0
        while start < file.frames {
            let count = min(chunk, file.frames - start)
            for i in 0..<count { left[i] = 0; right[i] = 0 }
            left.withUnsafeMutableBufferPointer { l in
                right.withUnsafeMutableBufferPointer { r in
                    file.mix(start: start, count: count, gain: 1, left: l.baseAddress!, right: r.baseAddress!)
                }
            }
            for i in 0..<count {
                var power = 0.0
                for c in 0..<channels {
                    let sample = c == 0 ? left[i] : right[i]
                    peak = max(peak, abs(sample))
                    var x = Double(sample)
                    for (s, stage) in stages.enumerated() {
                        let z = (s * channels + c) * 2
                        let y = stage.b[0] * x + state[z]
                        state[z] = stage.b[1] * x - stage.a[1] * y + state[z + 1]
                        state[z + 1] = stage.b[2] * x - stage.a[2] * y
                        x = y
                    }
                    power += x * x
                }
                sum += power
                filled += 1
                if filled == step {
                    steps.append(sum)
                    sum = 0
                    filled = 0
                }
            }
            start += count
        }
        guard steps.count >= 4 else { return (nil, Double(peak)) }
        let block = Double(step * 4)
        let blocks = (0...(steps.count - 4)).map { (steps[$0] + steps[$0 + 1] + steps[$0 + 2] + steps[$0 + 3]) / block }
        func level(_ power: Double) -> Double { -0.691 + 10 * log10(power) }
        let loud = blocks.filter { $0 > 0 && level($0) > -70 }
        guard !loud.isEmpty else { return (nil, Double(peak)) }
        let relative = level(loud.reduce(0, +) / Double(loud.count)) - 10
        let gated = loud.filter { level($0) > relative }
        return (level(gated.reduce(0, +) / Double(gated.count)), Double(peak))
    }
}
