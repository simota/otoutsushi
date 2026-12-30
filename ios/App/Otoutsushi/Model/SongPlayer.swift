import OtoutsushiKit
import Foundation
import Observation

/// The song on screen and, when it was opened from a playlist, the setlist around it: at
/// the end of a song the next one opens and plays by itself after its gap, with the
/// settings saved for it in the playlist (src/App.tsx).
@MainActor
@Observable
final class SongPlayer {
    private(set) var session: SongSession
    /// The playlist being played; nil for a song opened from the library.
    let playlistID: String?
    /// Whether the setlist starts again from its first song after its last.
    var loopsPlaylist: Bool {
        didSet { UserDefaults.standard.set(loopsPlaylist, forKey: "setlist.loop") }
    }
    /// When the next song starts by itself after its gap; nil when not waiting.
    private(set) var waitUntil: Date?
    private var waitTask: Task<Void, Never>?
    private let library: LibraryModel

    init(root: URL, playlistID: String?, library: LibraryModel) {
        self.playlistID = playlistID
        self.library = library
        session = SongSession(root: root)
        loopsPlaylist = UserDefaults.standard.bool(forKey: "setlist.loop")
        connect(session)
    }

    // MARK: Where the song is in the setlist

    var playlist: Playlist? { library.playlist(playlistID) }
    var root: String { session.root.lastPathComponent }
    /// The song's place in the playlist; nil once it was taken out, which ends the setlist.
    var item: PlaylistItem? { playlist?.item(root) }

    /// The song that follows after (1) or before (-1) this one; itself when it is the only
    /// one left to play and the setlist loops.
    func step(_ direction: Int) -> PlaylistItem? {
        guard item != nil else { return nil }
        return playlist?.step(root, direction, loop: loopsPlaylist, missing: library.missing)
    }

    /// The song the buttons move to; never this one, which would only reload it.
    func neighbour(_ direction: Int) -> PlaylistItem? {
        step(direction).flatMap { $0.root == root ? nil : $0 }
    }

    /// Whether this song plays at the setlist's even level (音量を揃える).
    var evensLoudness: Bool { item != nil && playlist?.normalize == true }

    /// Turns 音量を揃える on or off for the playlist, and for the song playing now.
    func setEvenLoudness(_ on: Bool) {
        guard let id = playlistID else { return }
        library.change(id) { $0.normalize = on }
        let session = session
        Task { await session.evenLoudness(evensLoudness) }
    }

    // MARK: Playing

    /// Opens the first song, with its saved settings, and plays it when asked.
    func start(autoplay: Bool) async {
        let session = session
        await session.load()
        guard session.ready else { return }
        if let practice = item?.practice { apply(practice, to: session) }
        await session.evenLoudness(evensLoudness)
        if autoplay { session.play() }
    }

    func close() {
        cancelWait()
        session.close()
    }

    /// Pausing during the gap stays at the start of the next song.
    func togglePlay() {
        if waitUntil != nil { cancelWait() } else { session.togglePlay() }
    }

    /// Moves to the previous (-1) or next (1) song, carrying on playing if it was.
    func skip(_ direction: Int) {
        guard let next = neighbour(direction) else { return }
        open(next, autoplay: session.playing || waitUntil != nil)
    }

    func open(_ next: PlaylistItem, autoplay: Bool, gap: Int = 0) {
        cancelWait()
        let previous = session
        previous.pause()
        let carried = Carried(previous)
        let session = SongSession(root: library.folder(next.root))
        connect(session)
        self.session = session
        Task {
            await session.load()
            // The previous song's output (silent, paused) runs until the next one's has
            // started, so the app keeps running in the background in between.
            previous.close()
            guard self.session === session, session.ready else { return }
            carried.apply(to: session)
            if let practice = next.practice { apply(practice, to: session) }
            await session.evenLoudness(evensLoudness)
            guard self.session === session else { return }
            if !autoplay { return }
            if gap > 0 { wait(gap) } else { session.play() }
        }
    }

    private func songEnded() {
        guard let next = step(1) else { return }
        let gap = next.practice?.gap.seconds ?? 0
        if next.root == root {
            // The only song left to play starts again without reloading, which would reset
            // the mixer changed by hand.
            session.seek(to: 0)
            if gap > 0 { wait(gap) } else { session.play() }
        } else {
            open(next, autoplay: true, gap: gap)
        }
    }

    private func wait(_ seconds: Int) {
        let session = session
        session.startOutput()
        waitUntil = Date().addingTimeInterval(Double(seconds))
        waitTask = Task {
            try? await Task.sleep(nanoseconds: UInt64(seconds) * 1_000_000_000)
            guard !Task.isCancelled, self.session === session else { return }
            waitUntil = nil
            session.play()
        }
    }

    func cancelWait() {
        waitTask?.cancel()
        waitTask = nil
        waitUntil = nil
    }

    private func connect(_ session: SongSession) {
        session.onEnded = { [weak self] in self?.songEnded() }
        if playlistID != nil { session.skipTrack = { [weak self] in self?.skip($0) } }
    }

    // MARK: Settings saved in the playlist

    /// A song started from its setlist plays with the settings saved for it there.
    private func apply(_ practice: PracticeSettings, to session: SongSession) {
        let p = session.project
        session.mixer = Practice.apply(practice.mixer, tracks: p.tracks, extras: p.extraStems)
        session.countIn = practice.gap.countIn
    }

    /// Saves the mixer and the gap before this song to its place in the playlist.
    func savePractice(_ gap: PracticeGap) {
        guard let id = playlistID, item != nil else { return }
        let p = session.project
        let practice = PracticeSettings(mixer: Practice.capture(session.mixer, tracks: p.tracks, extras: p.extraStems), gap: gap)
        let root = root
        library.change(id) { $0 = $0.settingPractice(root, practice) }
    }

    func clearPractice() {
        guard let id = playlistID else { return }
        let root = root
        library.change(id) { $0 = $0.settingPractice(root, nil) }
    }
}

/// What carries over to the next song of a setlist: the speed, the metronome and
/// count-in, and which instruments are muted or soloed. The key and the loop belong to
/// the song they were set for, as do its volume (saved with it) and the parts' volumes.
private struct Carried {
    let rate: Double
    let metronome: Bool
    let countIn: Bool
    let mixer: PracticeMixer

    @MainActor
    init(_ session: SongSession) {
        rate = session.rate
        metronome = session.metronome
        countIn = session.countIn
        var mixer = Practice.capture(session.mixer, tracks: session.project.tracks, extras: session.project.extraStems)
        mixer.volumes = [:]
        self.mixer = mixer
    }

    @MainActor
    func apply(to session: SongSession) {
        session.rate = rate
        session.metronome = metronome
        session.countIn = countIn
        let p = session.project
        session.mixer = Practice.apply(mixer, tracks: p.tracks, extras: p.extraStems)
    }
}
