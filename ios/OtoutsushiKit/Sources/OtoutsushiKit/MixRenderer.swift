import Foundation

/// The live mixer's signal path, independent of the audio API so it is tested on any
/// platform: the original recording and each separated part, read in step from one
/// position, mixed with the mixer's gains, looping a span, with metronome clicks and a
/// count-in. Speed and key change after this, in the system's time-pitch unit.
///
/// Gains follow MixerChannel.renderGains, so at unity the output is the recording's own
/// samples and no residual ("other") file has to be written to the phone.
public final class MixRenderer: @unchecked Sendable {
    public struct Source {
        public var file: WAVFile
        public var offsetFrames: Int
        public init(file: WAVFile, offsetFrames: Int) {
            self.file = file
            self.offsetFrames = offsetFrames
        }
    }

    public let sampleRate: Int
    public let frames: Int
    let original: WAVFile
    let stems: [Source]
    let lock = NSLock()

    // State shared with the control thread, guarded by `lock`.
    var position = 0
    var playing = false
    var loop: (start: Int, end: Int)?
    var originalGain: Float = 1
    var stemGains: [Float]
    var clicks: [(frame: Int, downbeat: Bool)] = []
    var metronome = false
    var clickGain: Float = 0.5
    var countIn: [(frame: Int, downbeat: Bool)] = []
    var countInLeft = 0
    var countInLength = 0
    public private(set) var laps = 0
    var endedFlag = false

    /// Clicks are short decaying tones: higher on the first beat of a bar.
    static let clickLength = 0.03

    public init(original: WAVFile, stems: [Source], durationSec: Double) throws {
        for stem in stems where stem.file.sampleRate != original.sampleRate {
            throw WAVError.unsupported("分離音のサンプルレートが原音と一致しません")
        }
        self.original = original
        self.stems = stems
        sampleRate = original.sampleRate
        // The song's length, not the file's, as mixer.py renders it.
        frames = min(original.frames, Int((durationSec * Double(original.sampleRate)).rounded(.up)))
        stemGains = Array(repeating: 0, count: stems.count)
    }

    func locked<T>(_ body: () -> T) -> T {
        lock.lock()
        defer { lock.unlock() }
        return body()
    }

    // MARK: Control

    public var currentTime: Double {
        locked { Double(position) / Double(sampleRate) }
    }

    public var isPlaying: Bool { locked { playing } }
    /// True once playback reached the end of the song (cleared by `play`).
    public var ended: Bool { locked { endedFlag } }
    public var countingIn: Bool { locked { countInLeft > 0 } }

    public func play() {
        locked {
            if position >= frames { position = loop?.start ?? 0 }
            endedFlag = false
            playing = true
        }
    }

    public func pause() { locked { playing = false } }

    public func seek(to seconds: Double) {
        locked {
            position = max(0, min(frames, Int((seconds * Double(sampleRate)).rounded())))
            countInLeft = 0
            endedFlag = false
        }
    }

    /// Loops `span`, or plays through when nil. A loop resets the lap count.
    public func setLoop(_ span: TimeSpan?) {
        locked {
            laps = 0
            guard let span else { loop = nil; return }
            let start = max(0, min(frames, Int(span.start * Double(sampleRate))))
            let end = max(0, min(frames, Int(span.end * Double(sampleRate))))
            loop = end - start >= sampleRate / 20 ? (start, end) : nil
        }
    }

    public func setGains(original: Double, stems: [Double]) {
        locked {
            originalGain = Float(original)
            for i in stemGains.indices { stemGains[i] = Float(i < stems.count ? stems[i] : 0) }
        }
    }

    /// Beat times for the metronome, in seconds; sorted.
    public func setClicks(_ beats: [(sec: Double, downbeat: Bool)], enabled: Bool, gain: Double = 0.5) {
        let frames = beats.map { (Int(($0.sec * Double(sampleRate)).rounded()), $0.downbeat) }
        locked {
            clicks = frames
            metronome = enabled
            clickGain = Float(gain)
        }
    }

    /// One bar of clicks before the music continues from the current position.
    public func startCountIn(beats: Int, secondsPerBeat: Double) {
        let step = Int((secondsPerBeat * Double(sampleRate)).rounded())
        locked {
            countIn = (0..<max(1, beats)).map { ($0 * step, $0 == 0) }
            countInLength = step * max(1, beats)
            countInLeft = countInLength
        }
    }

    // MARK: Rendering

    /// Fills `count` frames of non-interleaved stereo. Called on the audio thread.
    public func render(left: UnsafeMutablePointer<Float>, right: UnsafeMutablePointer<Float>, count: Int) {
        left.update(repeating: 0, count: count)
        right.update(repeating: 0, count: count)
        lock.lock()
        defer { lock.unlock() }
        guard playing else { return }
        var written = 0
        if countInLeft > 0 {
            let n = min(count, countInLeft)
            let at = countInLength - countInLeft
            addClicks(countIn, from: at, count: n, left: left, right: right, into: 0)
            countInLeft -= n
            written = n
        }
        while written < count {
            // Reaching the loop's end repeats it.
            if let loop, position == loop.end {
                position = loop.start
                laps += 1
            }
            // Before or inside the loop, play to its end; past it, to the song's end.
            let end = loop.map { position < $0.end ? $0.end : frames } ?? frames
            if position >= end {
                playing = false
                endedFlag = true
                break
            }
            let n = min(count - written, end - position)
            original.mix(start: position, count: n, gain: originalGain, left: left, right: right, into: written)
            for (i, stem) in stems.enumerated() {
                stem.file.mix(start: position - stem.offsetFrames, count: n, gain: stemGains[i], left: left, right: right, into: written)
            }
            if metronome { addClicks(clicks, from: position, count: n, left: left, right: right, into: written) }
            position += n
            written += n
        }
    }

    func addClicks(_ marks: [(frame: Int, downbeat: Bool)], from start: Int, count: Int, left: UnsafeMutablePointer<Float>, right: UnsafeMutablePointer<Float>, into: Int) {
        let length = Int(MixRenderer.clickLength * Double(sampleRate))
        // The first click that can still sound in this block.
        var low = 0, high = marks.count
        while low < high { let mid = (low + high) / 2; if marks[mid].frame + length <= start { low = mid + 1 } else { high = mid } }
        var i = low
        while i < marks.count, marks[i].frame < start + count {
            let mark = marks[i]
            let frequency = mark.downbeat ? 1760.0 : 1320.0
            let from = max(start, mark.frame), to = min(start + count, mark.frame + length)
            if from < to {
                for f in from..<to {
                    let t = Double(f - mark.frame) / Double(sampleRate)
                    let v = Float(sin(2 * .pi * frequency * t) * exp(-t * 120)) * clickGain
                    left[into + f - start] += v
                    right[into + f - start] += v
                }
            }
            i += 1
        }
    }
}
