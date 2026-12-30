import Foundation

public enum WAVError: Error, Equatable, LocalizedError {
    case notWAV, unsupported(String), truncated
    public var errorDescription: String? {
        switch self {
        case .notWAV: return "WAVファイルではありません"
        case let .unsupported(what): return "対応していないWAV形式です（\(what)）"
        case .truncated: return "WAVファイルが途中で切れています"
        }
    }
}

/// A WAV file read in place: the desktop stores the original and each separated part as
/// 32-bit float WAV (storage.import_audio, mixer.py). The file is memory-mapped, so a
/// 20-minute part is paged in as it plays instead of loaded whole.
public final class WAVFile: @unchecked Sendable {
    public enum Encoding: Equatable, Sendable { case float32, int16, int24, int32 }

    public let sampleRate: Int
    public let channels: Int
    public let encoding: Encoding
    public let frames: Int
    let data: Data
    let dataOffset: Int
    let bytesPerFrame: Int

    public convenience init(url: URL) throws {
        try self.init(data: Data(contentsOf: url, options: .alwaysMapped))
    }

    public init(data: Data) throws {
        self.data = data
        func u32(_ at: Int) -> UInt32 {
            data.withUnsafeBytes { raw in raw.loadUnaligned(fromByteOffset: at, as: UInt32.self).littleEndian }
        }
        func u16(_ at: Int) -> UInt16 {
            data.withUnsafeBytes { raw in raw.loadUnaligned(fromByteOffset: at, as: UInt16.self).littleEndian }
        }
        guard data.count >= 12, u32(0) == 0x4646_4952, u32(8) == 0x4556_4157 else { throw WAVError.notWAV }
        var at = 12
        var format: (tag: UInt16, channels: Int, rate: Int, bits: Int)?
        var payload: (offset: Int, length: Int)?
        while at + 8 <= data.count {
            let id = u32(at), size = Int(u32(at + 4))
            let body = at + 8
            if id == 0x2074_6D66 { // "fmt "
                guard size >= 16, body + 16 <= data.count else { throw WAVError.truncated }
                var tag = u16(body)
                if tag == 0xFFFE, size >= 40, body + 26 <= data.count { tag = u16(body + 24) }
                format = (tag, Int(u16(body + 2)), Int(u32(body + 4)), Int(u16(body + 14)))
            } else if id == 0x6174_6164 { // "data"
                // A writer that could not seek back leaves the size unset; take the rest.
                let length = size == 0 || size == 0xFFFF_FFFF ? data.count - body : min(size, data.count - body)
                payload = (body, length)
                break
            }
            at = body + size + (size & 1)
        }
        guard let format, let payload else { throw WAVError.notWAV }
        guard (1...8).contains(format.channels), format.rate > 0 else { throw WAVError.unsupported("チャンネル数") }
        switch (format.tag, format.bits) {
        case (3, 32): encoding = .float32
        case (1, 16): encoding = .int16
        case (1, 24): encoding = .int24
        case (1, 32): encoding = .int32
        default: throw WAVError.unsupported("形式\(format.tag)・\(format.bits)bit")
        }
        sampleRate = format.rate
        channels = format.channels
        bytesPerFrame = format.channels * format.bits / 8
        dataOffset = payload.offset
        frames = payload.length / bytesPerFrame
    }

    public var duration: Double { Double(frames) / Double(sampleRate) }

    /// Adds `gain` × frames `start..<start+count` into the stereo buffers at `into`.
    /// Frames outside the file add nothing; a mono file plays in both channels.
    public func mix(start: Int, count: Int, gain: Float, left: UnsafeMutablePointer<Float>, right: UnsafeMutablePointer<Float>, into: Int = 0) {
        guard gain != 0, count > 0 else { return }
        let first = max(0, start), last = min(frames, start + count)
        guard first < last else { return }
        let ch = channels
        data.withUnsafeBytes { raw in
            let base = raw.baseAddress!.advanced(by: dataOffset)
            for frame in first..<last {
                let out = into + frame - start
                let p = base.advanced(by: frame * bytesPerFrame)
                let l = sample(p, 0), r = ch > 1 ? sample(p, 1) : l
                left[out] += l * gain
                right[out] += r * gain
            }
        }
    }

    @inline(__always) func sample(_ frame: UnsafeRawPointer, _ channel: Int) -> Float {
        switch encoding {
        case .float32: return frame.loadUnaligned(fromByteOffset: channel * 4, as: Float.self)
        case .int16: return Float(Int16(littleEndian: frame.loadUnaligned(fromByteOffset: channel * 2, as: Int16.self))) / 32768
        case .int32: return Float(Int32(littleEndian: frame.loadUnaligned(fromByteOffset: channel * 4, as: Int32.self))) / 2_147_483_648
        case .int24:
            let b = frame.advanced(by: channel * 3).assumingMemoryBound(to: UInt8.self)
            let v = Int32(bitPattern: (UInt32(b[0]) << 8) | (UInt32(b[1]) << 16) | (UInt32(b[2]) << 24)) >> 8
            return Float(v) / 8_388_608
        }
    }

    /// The loudest sample of each of `count` equal blocks, at most 1: the waveform the
    /// library and player draw (storage.import_audio uses 1600 blocks).
    public func peaks(blocks count: Int = 1600) -> [Double] {
        guard frames > 0 else { return [] }
        let size = max(1, (frames + count - 1) / count)
        var result: [Double] = []
        result.reserveCapacity(count)
        data.withUnsafeBytes { raw in
            let base = raw.baseAddress!.advanced(by: dataOffset)
            var start = 0
            while start < frames {
                var peak: Float = 0
                for frame in start..<min(frames, start + size) {
                    let p = base.advanced(by: frame * bytesPerFrame)
                    for c in 0..<channels { peak = max(peak, abs(sample(p, c))) }
                }
                result.append(Double(min(1, peak)))
                start += size
            }
        }
        return result
    }
}

/// Writes 32-bit float WAV incrementally, as the desktop stores the original recording.
public final class WAVWriter {
    let handle: FileHandle
    let channels: Int
    public let sampleRate: Int
    public private(set) var frames = 0

    public init(url: URL, sampleRate: Int, channels: Int) throws {
        FileManager.default.createFile(atPath: url.path, contents: nil)
        handle = try FileHandle(forWritingTo: url)
        self.sampleRate = sampleRate
        self.channels = channels
        try handle.write(contentsOf: WAVWriter.header(sampleRate: sampleRate, channels: channels, frames: 0))
    }

    static func header(sampleRate: Int, channels: Int, frames: Int) -> Data {
        var d = Data()
        func u32(_ v: Int) { var x = UInt32(truncatingIfNeeded: v).littleEndian; withUnsafeBytes(of: &x) { d.append(contentsOf: $0) } }
        func u16(_ v: Int) { var x = UInt16(truncatingIfNeeded: v).littleEndian; withUnsafeBytes(of: &x) { d.append(contentsOf: $0) } }
        let bytes = frames * channels * 4
        d.append(contentsOf: Array("RIFF".utf8)); u32(36 + bytes); d.append(contentsOf: Array("WAVE".utf8))
        d.append(contentsOf: Array("fmt ".utf8)); u32(16); u16(3); u16(channels); u32(sampleRate)
        u32(sampleRate * channels * 4); u16(channels * 4); u16(32)
        d.append(contentsOf: Array("data".utf8)); u32(bytes)
        return d
    }

    /// Appends interleaved samples.
    public func write(interleaved samples: [Float]) throws {
        var bytes = Data(capacity: samples.count * 4)
        for s in samples { var v = s.bitPattern.littleEndian; withUnsafeBytes(of: &v) { bytes.append(contentsOf: $0) } }
        try handle.write(contentsOf: bytes)
        frames += samples.count / channels
    }

    public func close() throws {
        try handle.seek(toOffset: 0)
        try handle.write(contentsOf: WAVWriter.header(sampleRate: sampleRate, channels: channels, frames: frames))
        try handle.close()
    }
}
