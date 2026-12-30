import OtoutsushiKit
import SwiftUI

/// One song: the waveform with its sections and loop on top, the player, chord sheet,
/// lyrics or TAB below, and the transport at the bottom. The mixer opens as a sheet.
/// Opened from a playlist, the setlist plays on from it song after song.
struct SongScreen: View {
    @State private var player: SongPlayer
    private let autoplay: Bool
    @AppStorage("song.tab") private var tab: SongTab = .player
    @State private var showMixer = false
    @State private var showTrainer = false
    @State private var showBars = false
    @State private var showSetlist = false
    /// Set once the sample's practice hint was closed or its mixer opened; shown only once.
    @AppStorage("sampleHintSeen") private var sampleHintSeen = false

    init(root: URL, playlistID: String? = nil, autoplay: Bool = false, library: LibraryModel) {
        self.autoplay = autoplay
        _player = State(initialValue: SongPlayer(root: root, playlistID: playlistID, library: library))
    }

    private var session: SongSession { player.session }

    var body: some View {
        Group {
            if let error = session.loadError {
                ContentUnavailableView("曲を開けません", systemImage: "exclamationmark.triangle", description: Text(error))
            } else if !session.ready {
                ProgressView("曲を開いています…")
            } else {
                content
            }
        }
        .navigationTitle(session.project.title)
        .navigationBarTitleDisplayMode(.inline)
        .safeAreaInset(edge: .top, spacing: 0) {
            if player.item != nil { SetlistStrip(player: player, showSetlist: $showSetlist) }
        }
        .task { await player.start(autoplay: autoplay) }
        .onDisappear { player.close() }
        .sheet(isPresented: $showSetlist) {
            SetlistView(player: player).presentationDetents([.medium, .large])
        }
    }

    private var content: some View {
        VStack(spacing: 0) {
            WaveformView(session: session)
                .frame(height: 96)
                .padding(.horizontal)
                .padding(.top, 8)
            LoopRow(session: session, showBars: $showBars)
                .padding(.horizontal)
            Picker("表示", selection: $tab) {
                ForEach(SongTab.allCases) { Text($0.label).tag($0) }
            }
            .pickerStyle(.segmented)
            .padding(.horizontal)
            .padding(.vertical, 8)
            .accessibilityIdentifier("songTabs")
            if session.project.id == SampleSong.projectID, !sampleHintSeen {
                SampleHint(openMixer: { showMixer = true }, close: { sampleHintSeen = true })
                    .padding(.horizontal)
                    .padding(.bottom, 8)
            }
            Group {
                switch tab {
                case .player: PlayerPanel(session: session)
                case .chords: ChordSheetView(session: session)
                case .lyrics: LyricsView(session: session)
                case .tab: TabTextView(session: session)
                }
            }
            .frame(maxHeight: .infinity)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) {
            TransportBar(player: player, showMixer: $showMixer, showTrainer: $showTrainer)
        }
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                NotationMenu(session: session)
                ExportMenu(session: session)
            }
        }
        .sheet(isPresented: $showMixer) {
            MixerView(session: session).presentationDetents([.medium, .large])
        }
        .onChange(of: showMixer) { _, shown in
            if shown, session.project.id == SampleSong.projectID { sampleHintSeen = true }
        }
        .sheet(isPresented: $showTrainer) {
            TrainerView(session: session).presentationDetents([.medium])
        }
        .sheet(isPresented: $showBars) {
            BarPickerView(session: session).presentationDetents([.height(280)])
        }
    }
}

/// One line on the sample song: mute a part in the mixer and play it yourself.
struct SampleHint: View {
    let openMixer: () -> Void
    let close: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Text("ギターをミュートすると、代わりに弾いて合わせられます。")
                .font(.callout)
                .accessibilityIdentifier("sampleHint")
            Spacer(minLength: 0)
            Button("ミキサーを開く", action: openMixer)
                .font(.callout.bold())
                .accessibilityIdentifier("sampleHintMixer")
            Button(action: close) { Image(systemName: "xmark") }
                .accessibilityLabel("閉じる")
        }
        .padding(12)
        .background(Color.accentColor.opacity(0.12), in: RoundedRectangle(cornerRadius: 10))
    }
}

enum SongTab: String, CaseIterable, Identifiable {
    case player, chords, lyrics, tab
    var id: Self { self }
    var label: String {
        switch self {
        case .player: return "プレイヤー"
        case .chords: return "コード譜"
        case .lyrics: return "歌詞"
        case .tab: return "TAB"
        }
    }
}

/// The part whose tuning and capo name chord shapes, and how chords are named.
struct NotationMenu: View {
    @Bindable var session: SongSession

    var body: some View {
        Menu {
            Picker("コードの表記", selection: $session.notation) {
                ForEach(ChordNotation.allCases, id: \.self) { Text($0.label).tag($0) }
            }
            if !session.project.tracks.isEmpty {
                Picker("パート", selection: $session.trackIndex) {
                    ForEach(session.project.tracks.indices, id: \.self) { i in
                        let t = session.project.tracks[i]
                        Text(t.instrument.isFretted ? "\(t.name)（\(Theory.tuningLabel(t))）" : t.name).tag(i)
                    }
                }
            }
            if session.semitones != 0, session.notation != .degree {
                Toggle("コード譜をキー\(session.semitones > 0 ? "+" : "−")\(abs(session.semitones))で表記", isOn: $session.sheetInPlaybackKey)
            }
        } label: {
            Label("コードの表記", systemImage: "textformat.abc")
        }
    }
}
