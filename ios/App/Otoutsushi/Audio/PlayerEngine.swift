import AVFoundation
import OtoutsushiKit
import MediaPlayer

/// The audio path: the mixer core renders the original and the separated parts in step,
/// then the system time-pitch unit changes speed and key independently, as the desktop's
/// WSOLA player does. With speed 1× and no key change the unit is bypassed, so the
/// recording plays sample for sample.
final class PlayerEngine {
    let renderer: MixRenderer
    private let engine = AVAudioEngine()
    private let timePitch = AVAudioUnitTimePitch()
    private var source: AVAudioSourceNode!
    private var observers: [NSObjectProtocol] = []
    /// Called on the main thread when an interruption or a route change paused playback.
    @MainActor var onExternalPause: (() -> Void)?

    init(renderer: MixRenderer) throws {
        self.renderer = renderer
        guard let format = AVAudioFormat(standardFormatWithSampleRate: Double(renderer.sampleRate), channels: 2) else {
            throw WAVError.unsupported("サンプルレート")
        }
        let core = renderer
        source = AVAudioSourceNode(format: format) { _, _, frameCount, audioBufferList -> OSStatus in
            let buffers = UnsafeMutableAudioBufferListPointer(audioBufferList)
            guard buffers.count >= 2,
                  let left = buffers[0].mData?.assumingMemoryBound(to: Float.self),
                  let right = buffers[1].mData?.assumingMemoryBound(to: Float.self) else { return noErr }
            core.render(left: left, right: right, count: Int(frameCount))
            return noErr
        }
        engine.attach(source)
        engine.attach(timePitch)
        engine.connect(source, to: timePitch, format: format)
        engine.connect(timePitch, to: engine.mainMixerNode, format: format)
        timePitch.bypass = true
        observe()
    }

    deinit {
        observers.forEach(NotificationCenter.default.removeObserver)
        engine.stop()
    }

    static func activateSession() {
        let session = AVAudioSession.sharedInstance()
        try? session.setCategory(.playback, mode: .default, options: [])
        try? session.setActive(true)
    }

    func start() throws {
        PlayerEngine.activateSession()
        if !engine.isRunning {
            engine.prepare()
            try engine.start()
        }
    }

    func play() throws {
        try start()
        renderer.play()
    }

    func pause() { renderer.pause() }

    /// Speed 0.5–1.5× and key ±12 semitones, independent of each other.
    func set(rate: Double, semitones: Int) {
        timePitch.rate = Float(rate)
        timePitch.pitch = Float(semitones * 100)
        timePitch.bypass = abs(rate - 1) < 0.001 && semitones == 0
    }

    var volume: Float {
        get { engine.mainMixerNode.outputVolume }
        set { engine.mainMixerNode.outputVolume = newValue }
    }

    private func observe() {
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            guard let self, let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
                  AVAudioSession.InterruptionType(rawValue: raw) == .began, self.renderer.isPlaying else { return }
            self.pause()
            MainActor.assumeIsolated { self.onExternalPause?() }
        })
        observers.append(center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { [weak self] note in
            // Unplugged headphones: stop rather than play aloud, as the system players do.
            guard let self, let raw = note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt,
                  AVAudioSession.RouteChangeReason(rawValue: raw) == .oldDeviceUnavailable, self.renderer.isPlaying else { return }
            self.pause()
            MainActor.assumeIsolated { self.onExternalPause?() }
        })
        observers.append(center.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { [weak self] _ in
            // The output changed (e.g. a Bluetooth device): the engine stopped and is restarted.
            guard let self else { return }
            try? self.start()
        })
    }
}

/// Lock-screen and Control Center controls for the song being practised.
@MainActor
enum NowPlaying {
    /// The session the controls act on.
    private static var owner: ObjectIdentifier?

    static func update(title: String, duration: Double, elapsed: Double, rate: Double, playing: Bool) {
        MPNowPlayingInfoCenter.default().nowPlayingInfo = [
            MPMediaItemPropertyTitle: title,
            MPMediaItemPropertyPlaybackDuration: duration,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: elapsed,
            MPNowPlayingInfoPropertyPlaybackRate: playing ? rate : 0,
        ]
    }

    static func clear() {
        owner = nil
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
        let c = MPRemoteCommandCenter.shared()
        for command in [c.playCommand, c.pauseCommand, c.togglePlayPauseCommand, c.changePlaybackPositionCommand, c.nextTrackCommand, c.previousTrackCommand] {
            command.removeTarget(nil)
        }
    }

    /// Clears the controls if they still belong to `session`: a setlist connects the next
    /// song before it closes the one that ended.
    static func disconnect(_ session: SongSession) {
        if owner == ObjectIdentifier(session) { clear() }
    }

    static func connect(_ session: SongSession) {
        clear()
        owner = ObjectIdentifier(session)
        let c = MPRemoteCommandCenter.shared()
        let inSetlist = session.skipTrack != nil
        c.nextTrackCommand.isEnabled = inSetlist
        c.previousTrackCommand.isEnabled = inSetlist
        if inSetlist {
            c.nextTrackCommand.addTarget { [weak session] _ in session?.skipTrack?(1); return .success }
            c.previousTrackCommand.addTarget { [weak session] _ in session?.skipTrack?(-1); return .success }
        }
        c.playCommand.addTarget { [weak session] _ in session?.play(); return .success }
        c.pauseCommand.addTarget { [weak session] _ in session?.pause(); return .success }
        c.togglePlayPauseCommand.addTarget { [weak session] _ in session?.togglePlay(); return .success }
        c.changePlaybackPositionCommand.addTarget { [weak session] event in
            guard let event = event as? MPChangePlaybackPositionCommandEvent else { return .commandFailed }
            session?.seek(to: event.positionTime)
            return .success
        }
    }
}
