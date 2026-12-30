import OtoutsushiKit
import Foundation
import Observation

/// One open song: its score data, the practice settings and the playback engine.
@MainActor
@Observable
final class SongSession {
    let root: URL
    private(set) var project: Project
    private(set) var channels: [MixerChannel] = []
    /// Why the separated parts cannot be mixed, when they cannot (the original still plays).
    private(set) var mixerProblem: String?
    private(set) var loadError: String?
    private var engine: PlayerEngine?

    // Playback
    private(set) var currentTime: Double = 0
    private(set) var playing = false
    private(set) var countingIn = false
    var rate: Double = 1 { didSet { applyTimePitch(); stopTrainerIfManual(oldValue) } }
    var semitones: Int = 0 { didSet { applyTimePitch() } }
    /// The song's own volume, saved with it (playback.json) once the slider rests.
    var volume: Double = 1 {
        didSet {
            applyVolume()
            if engine != nil, volume != oldValue { saveVolume() }
        }
    }
    /// The gain that evens this song's loudness with the setlist's others (音量を揃える),
    /// on top of its volume.
    private(set) var levelGain: Double = 1 { didSet { applyVolume() } }
    private var volumeSave: Task<Void, Never>?
    var mixer = MixerState() { didSet { applyGains() } }
    /// The selected span: it loops, and a new span restarts the trainer from its first speed.
    var loop: TimeSpan? {
        didSet {
            engine?.renderer.setLoop(loop)
            trainerLaps = 0
            if loop == nil { trainer = nil } else if let t = trainer { setRate(t.start) }
        }
    }
    var snapToBars: Bool { didSet { UserDefaults.standard.set(snapToBars, forKey: "loop.snapToBars") } }
    var metronome = false { didSet { applyClicks() } }
    var countIn = false

    // Speed trainer
    private(set) var trainer: Trainer?
    private(set) var trainerLaps = 0
    private var settingRate = false
    var trainerSettings: Trainer {
        didSet { if let data = try? JSONEncoder().encode(trainerSettings) { UserDefaults.standard.set(data, forKey: "trainer") } }
    }

    // How chords are named
    var notation: ChordNotation { didSet { UserDefaults.standard.set(notation.rawValue, forKey: "chords.notation") } }
    var trackIndex: Int = 0
    var sheetInPlaybackKey = false

    private var ticker: Task<Void, Never>?
    private var ended = false
    /// Closed before it finished loading: nothing is started then.
    private var closed = false
    /// Called once each time playback reaches the end of the song.
    var onEnded: (() -> Void)?
    /// Moves to the previous (-1) or next (1) song of the setlist; nil outside one. Read when
    /// the song loads, for the lock screen's track buttons.
    var skipTrack: ((Int) -> Void)?

    init(root: URL) {
        self.root = root
        project = Project(title: root.lastPathComponent, durationSec: 1)
        let defaults = UserDefaults.standard
        snapToBars = defaults.bool(forKey: "loop.snapToBars")
        notation = ChordNotation(rawValue: defaults.string(forKey: "chords.notation") ?? "") ?? .sounding
        trainerSettings = (defaults.data(forKey: "trainer").flatMap { try? JSONDecoder().decode(Trainer.self, from: $0) } ?? .standard).validated
    }

    // MARK: Loading

    func load() async {
        guard engine == nil, loadError == nil, !closed else { return }
        let root = root
        let loaded = await Task.detached { () -> Result<(Project, MixRenderer, [MixerChannel], String?, Double), Error> in
            Result {
                let project = try ProjectFile.load(root)
                let volume = PlaybackFile.volume(root)
                let original = try WAVFile(url: ProjectFile.asset(root, project.audio))
                var channels = MixerChannel.channels(project)
                var stems: [MixRenderer.Source] = []
                var problem: String?
                do {
                    for c in channels {
                        let file = try WAVFile(url: ProjectFile.asset(root, c.path))
                        guard file.sampleRate == original.sampleRate else { throw LibraryError.sampleRateMismatch }
                        stems.append(.init(file: file, offsetFrames: c.offsetFrames(sampleRate: original.sampleRate)))
                    }
                } catch {
                    // The recording still plays; the mixer is left out.
                    problem = "分離音を読み込めないため、原音のみ再生します（\(error.localizedDescription)）"
                    channels = []
                    stems = []
                }
                let renderer = try MixRenderer(original: original, stems: stems, durationSec: project.durationSec)
                return (project, renderer, channels, problem, volume)
            }
        }.value
        if closed { return }
        switch loaded {
        case let .failure(e):
            loadError = e.localizedDescription
        case let .success((project, renderer, channels, problem, volume)):
            self.project = project
            self.volume = volume
            self.channels = channels
            mixerProblem = problem
            trackIndex = project.tracks.firstIndex { $0.instrument == .guitar } ?? 0
            do {
                let engine = try PlayerEngine(renderer: renderer)
                engine.onExternalPause = { [weak self] in self?.syncState() }
                self.engine = engine
                applyVolume()
                applyGains()
                applyClicks()
                applyTimePitch()
                NowPlaying.connect(self)
            } catch {
                loadError = "再生を準備できません：\(error.localizedDescription)"
            }
        }
    }

    private func applyVolume() {
        engine?.volume = Float(volume * levelGain)
    }

    /// Plays the song at the setlist's even level, measuring it the first time (the
    /// measurement is kept with the song), or at its own volume alone.
    func evenLoudness(_ on: Bool) async {
        guard on else { levelGain = 1; return }
        let root = root
        let gain = await Task.detached { (try? Loudness.measure(root)).map(Loudness.correction) ?? 1 }.value
        if !closed { levelGain = gain }
    }

    private func saveVolume() {
        volumeSave?.cancel()
        let root = root, volume = volume
        volumeSave = Task {
            try? await Task.sleep(nanoseconds: 300_000_000)
            guard !Task.isCancelled else { return }
            await Task.detached { try? PlaybackFile.saveVolume(volume, to: root) }.value
        }
    }

    func close() {
        closed = true
        ticker?.cancel()
        engine?.pause()
        engine = nil
        NowPlaying.disconnect(self)
    }

    /// Starts the audio output without playing, so the app keeps running in the background
    /// while a setlist waits before this song.
    func startOutput() {
        try? engine?.start()
    }

    var ready: Bool { engine != nil }

    // MARK: Transport

    func play() {
        guard let engine else { return }
        if countIn, !playing {
            let tick = project.ticks(atSeconds: currentTime)
            engine.renderer.startCountIn(beats: project.beats, secondsPerBeat: 60 / project.bpm(atTick: tick) * 4 / Double(project.beatType))
        }
        do {
            try engine.play()
        } catch {
            loadError = "再生できません：\(error.localizedDescription)"
            return
        }
        startTicker()
        syncState()
    }

    func pause() {
        engine?.pause()
        syncState()
    }

    func togglePlay() { playing ? pause() : play() }

    func seek(to seconds: Double) {
        engine?.renderer.seek(to: max(0, min(project.durationSec, seconds)))
        syncState()
    }

    func skip(_ seconds: Double) { seek(to: currentTime + seconds) }

    private func startTicker() {
        ticker?.cancel()
        ticker = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 33_000_000)
                guard let self else { return }
                self.syncState()
                if !self.playing { return }
            }
        }
    }

    private func syncState() {
        guard let renderer = engine?.renderer else { return }
        currentTime = renderer.currentTime
        playing = renderer.isPlaying
        countingIn = renderer.countingIn
        if renderer.ended != ended {
            ended = renderer.ended
            if ended { onEnded?() }
        }
        if trainer != nil, renderer.laps != trainerLaps {
            trainerLaps = renderer.laps
            setRate(trainer!.rate(afterLaps: trainerLaps))
        }
        NowPlaying.update(title: project.title, duration: project.durationSec, elapsed: currentTime, rate: rate, playing: playing)
    }

    // MARK: Settings applied to the engine

    private func applyGains() {
        let g = MixerChannel.renderGains(channels, mixer)
        engine?.renderer.setGains(original: g.original, stems: g.stems)
    }

    private func applyClicks() {
        engine?.renderer.setClicks(Timeline.beats(project, in: TimeSpan(start: 0, end: project.durationSec)), enabled: metronome)
    }

    private func applyTimePitch() {
        engine?.set(rate: rate, semitones: semitones)
        NowPlaying.update(title: project.title, duration: project.durationSec, elapsed: currentTime, rate: rate, playing: playing)
    }

    // MARK: Loops

    /// A span dragged on the waveform, snapped to bar lines when asked.
    func setLoop(dragged span: TimeSpan) {
        guard span.length > 0.05 else { loop = nil; return }
        loop = snapToBars ? (BarRange.snapToBars(project, span) ?? span) : span
    }

    func shiftLoop(_ direction: Int) {
        guard let loop, let next = BarRange.shiftSpan(project, loop, direction: direction) else { return }
        self.loop = next
        seek(to: next.start)
    }

    func loopMeasures(first: Int, last: Int) -> Bool {
        guard let span = BarRange.measuresSpan(project, first: first, last: last) else { return false }
        loop = span
        seek(to: span.start)
        return true
    }

    // MARK: Speed trainer

    func startTrainer() {
        let t = trainerSettings.validated
        trainerSettings = t
        if loop == nil { loop = TimeSpan(start: 0, end: project.durationSec) }
        trainer = t
        trainerLaps = 0
        engine?.renderer.setLoop(loop)
        setRate(t.start)
        seek(to: loop!.start)
        play()
    }

    func stopTrainer() { trainer = nil }

    private func setRate(_ value: Double) {
        settingRate = true
        rate = value
        settingRate = false
    }

    /// Changing the speed by hand ends the trainer, as on the desktop.
    private func stopTrainerIfManual(_ old: Double) {
        if !settingRate, trainer != nil, old != rate { trainer = nil }
    }

    // MARK: Chord naming

    var track: Track? { project.tracks.indices.contains(trackIndex) ? project.tracks[trackIndex] : nil }

    var naming: ChordNaming {
        ChordNaming(project: project, track: track, notation: notation, semitones: semitones, sheetInPlaybackKey: sheetInPlaybackKey)
    }
}
