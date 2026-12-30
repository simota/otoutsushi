import AVFoundation
import OtoutsushiKit

/// Converts a recording to the desktop's stored original: 44.1 kHz stereo 32-bit float
/// WAV, at most 20 minutes (storage.import_audio converts with FFmpeg to the same).
enum AudioImporter {
    static let maxBytes = 500 * 1024 * 1024
    static let maxSeconds = 1201.0
    static let extensions: Set<String> = ["wav", "mp3", "flac", "m4a", "aif", "aiff", "caf"]

    enum Failure: LocalizedError {
        case unsupported, unreadable
        var errorDescription: String? {
            switch self {
            case .unsupported: return "WAV、MP3、FLAC、M4Aファイルを選択してください"
            case .unreadable: return "音声を読み込めません。破損または非対応のコーデックです"
            }
        }
    }

    static func convert(_ source: URL, to destination: URL, cancelled: () -> Bool = { false }) throws {
        guard extensions.contains(source.pathExtension.lowercased()) else { throw Failure.unsupported }
        let size = (try? source.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
        if size > maxBytes { throw Library.ImportError.tooLarge }
        let input: AVAudioFile
        do { input = try AVAudioFile(forReading: source) } catch { throw Failure.unreadable }
        guard let output = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 44100, channels: 2, interleaved: true),
              let converter = AVAudioConverter(from: input.processingFormat, to: output) else { throw Failure.unreadable }
        // A mono recording plays in both channels.
        if input.processingFormat.channelCount == 1 { converter.channelMap = [0, 0] }
        let writer = try WAVWriter(url: destination, sampleRate: 44100, channels: 2)
        let inBuffer = AVAudioPCMBuffer(pcmFormat: input.processingFormat, frameCapacity: 16384)!
        let outBuffer = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: 32768)!
        let limit = Int(maxSeconds * 44100)
        var finished = false
        var readError: Error?
        do {
            while writer.frames < limit {
                if cancelled() { throw CancellationError() }
                outBuffer.frameLength = 0
                var error: NSError?
                let status = converter.convert(to: outBuffer, error: &error) { _, inputStatus in
                    if finished { inputStatus.pointee = .endOfStream; return nil }
                    do {
                        try input.read(into: inBuffer)
                    } catch {
                        readError = error
                        finished = true
                        inputStatus.pointee = .endOfStream
                        return nil
                    }
                    if inBuffer.frameLength == 0 {
                        finished = true
                        inputStatus.pointee = .endOfStream
                        return nil
                    }
                    inputStatus.pointee = .haveData
                    return inBuffer
                }
                if status == .error || readError != nil { throw Failure.unreadable }
                let frames = min(Int(outBuffer.frameLength), limit - writer.frames)
                if frames > 0, let data = outBuffer.floatChannelData {
                    let samples = Array(UnsafeBufferPointer(start: data[0], count: frames * 2))
                    for s in samples where !s.isFinite { throw Failure.unreadable }
                    try writer.write(interleaved: samples)
                }
                if status == .endOfStream || (finished && outBuffer.frameLength == 0) { break }
            }
            try writer.close()
        } catch {
            try? writer.close()
            throw error
        }
    }
}
