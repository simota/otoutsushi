import OtoutsushiKit
import SwiftUI

/// Play, the position, speed and key, metronome and count-in, the speed trainer and
/// the mixer. Changing any of them while playing does not stop playback.
struct TransportBar: View {
    let player: SongPlayer
    @Binding var showMixer: Bool
    @Binding var showTrainer: Bool

    var body: some View {
        @Bindable var session = player.session
        // Waiting for the setlist's next song counts as playing: the button stops the wait.
        let playing = session.playing || player.waitUntil != nil
        VStack(spacing: 8) {
            HStack {
                Text(Theory.timeLabel(session.currentTime)).monospacedDigit()
                Spacer()
                if session.countingIn { Text("カウント中…").foregroundStyle(.orange) }
                if let trainer = session.trainer {
                    Text("段階練習 \(String(format: "%.2f", session.rate))× → \(String(format: "%.2f", trainer.target))×")
                        .foregroundStyle(.orange)
                        .lineLimit(1)
                }
                Spacer()
                Text(Theory.timeLabel(session.project.durationSec)).monospacedDigit().foregroundStyle(.secondary)
            }
            .font(.caption)
            HStack(spacing: 0) {
                Button { session.skip(-5) } label: { Image(systemName: "gobackward.5") }
                    .accessibilityLabel("5秒戻る")
                    .frame(maxWidth: .infinity)
                Button { player.togglePlay() } label: {
                    Image(systemName: playing ? "pause.circle.fill" : "play.circle.fill").font(.system(size: 44))
                }
                .accessibilityLabel(playing ? "一時停止" : "再生")
                .accessibilityIdentifier("playPause")
                .frame(maxWidth: .infinity)
                Button { session.skip(5) } label: { Image(systemName: "goforward.5") }
                    .accessibilityLabel("5秒進む")
                    .frame(maxWidth: .infinity)
                Menu {
                    Picker("速度", selection: $session.rate) {
                        ForEach(stride(from: 0.5, through: 1.5001, by: 0.05).map { ($0 * 100).rounded() / 100 }, id: \.self) {
                            Text(String(format: "%.2f×", $0)).tag($0)
                        }
                    }
                } label: {
                    VStack(spacing: 0) {
                        Text(String(format: "%.2f×", session.rate)).font(.callout.monospacedDigit().bold())
                        Text("速度").font(.caption2)
                    }
                }
                .accessibilityLabel("速度 \(String(format: "%.2f", session.rate))倍")
                .frame(maxWidth: .infinity)
                Menu {
                    Picker("キー", selection: $session.semitones) {
                        ForEach((-12...12).reversed(), id: \.self) { Text($0 == 0 ? "原曲キー" : ($0 > 0 ? "+\($0)" : "−\(-$0)")).tag($0) }
                    }
                } label: {
                    VStack(spacing: 0) {
                        Text(session.semitones == 0 ? "±0" : (session.semitones > 0 ? "+\(session.semitones)" : "−\(-session.semitones)"))
                            .font(.callout.monospacedDigit().bold())
                        Text("キー").font(.caption2)
                    }
                }
                .accessibilityLabel("キー \(session.semitones)半音")
                .frame(maxWidth: .infinity)
            }
            HStack(spacing: 0) {
                Toggle(isOn: $session.countIn) { Label("カウントイン", systemImage: "timer") }
                    .frame(maxWidth: .infinity)
                Toggle(isOn: $session.metronome) { Label("メトロノーム", systemImage: "metronome") }
                    .frame(maxWidth: .infinity)
                Button {
                    if session.trainer != nil { session.stopTrainer() } else { showTrainer = true }
                } label: {
                    Label("段階練習", systemImage: session.trainer != nil ? "gauge.with.dots.needle.67percent" : "gauge.with.dots.needle.33percent")
                }
                .tint(session.trainer != nil ? .orange : nil)
                .frame(maxWidth: .infinity)
                Button { showMixer = true } label: { Label("ミキサー", systemImage: "slider.vertical.3") }
                    .accessibilityIdentifier("mixer")
                    .frame(maxWidth: .infinity)
            }
            .toggleStyle(.button)
            .labelStyle(.iconOnly)
            .font(.title3)
        }
        .padding(.horizontal)
        .padding(.top, 8)
        .padding(.bottom, 4)
        .background(.bar)
    }
}

/// Volume, mute and solo for each separated part and the rest of the recording.
struct MixerView: View {
    @Bindable var session: SongSession
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack {
                        Image(systemName: "speaker.fill").accessibilityHidden(true)
                        Slider(value: $session.volume, in: 0...1) { Text("この曲の音量") }
                        Image(systemName: "speaker.wave.3.fill").accessibilityHidden(true)
                    }
                } header: { Text("この曲の音量") } footer: { Text("曲ごとに保存し、次に開いたときもこの音量で再生します。") }
                Section {
                    if session.channels.isEmpty {
                        Text(session.mixerProblem ?? "この曲には分離したパートがありません。デスクトップ版でバンド音源として採譜すると、パートごとに調整できます。")
                            .font(.callout)
                            .foregroundStyle(.secondary)
                    } else {
                        ForEach(rows, id: \.id) { row in
                            MixerRow(session: session, id: row.id, name: row.name)
                        }
                    }
                } header: { Text("パート") } footer: {
                    if !session.channels.isEmpty {
                        Text("Mでミュート、Sでソロ。「その他」は原音から分離したパートを除いた残りの音です。")
                    }
                }
            }
            .navigationTitle("ミキサー")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("閉じる") { dismiss() } } }
        }
    }

    /// One row per part with a separated stem (copied parts share their stem's row),
    /// then the rest of the recording.
    var rows: [(id: String, name: String)] {
        let p = session.project
        var result: [(id: String, name: String)] = []
        for c in session.channels {
            for id in c.trackIDs {
                let name = p.tracks.first { $0.id == id }?.name ?? p.extraStems.first { $0.id == id }?.name ?? id
                result.append((id: id, name: name))
            }
        }
        return result + [(id: "other", name: "その他")]
    }
}

struct MixerRow: View {
    @Bindable var session: SongSession
    let id: String
    let name: String

    var body: some View {
        let muted = session.mixer.muted.contains(id)
        let solo = session.mixer.solo == id
        VStack(alignment: .leading) {
            HStack {
                Text(name).font(.headline)
                Spacer()
                Button("M") {
                    if muted { session.mixer.muted.remove(id) } else { session.mixer.muted.insert(id) }
                }
                .buttonStyle(.bordered)
                .tint(muted ? .red : .gray)
                .accessibilityLabel("\(name)をミュート")
                .accessibilityValue(muted ? "オン" : "オフ")
                Button("S") { session.mixer.solo = solo ? nil : id }
                    .buttonStyle(.bordered)
                    .tint(solo ? .yellow : .gray)
                    .accessibilityLabel("\(name)をソロ")
                    .accessibilityValue(solo ? "オン" : "オフ")
            }
            Slider(value: Binding(get: { session.mixer.volumes[id] ?? 1 }, set: { session.mixer.volumes[id] = $0 }), in: 0...1) {
                Text("\(name)の音量")
            }
        }
        .padding(.vertical, 4)
    }
}

/// The speed trainer: start slow and speed up by a step every few loops.
struct TrainerView: View {
    @Bindable var session: SongSession
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Stepper("開始速度：\(String(format: "%.2f", session.trainerSettings.start))×", value: $session.trainerSettings.start, in: 0.5...1.5, step: 0.05)
                    Stepper("目標速度：\(String(format: "%.2f", session.trainerSettings.target))×", value: $session.trainerSettings.target, in: 0.5...1.5, step: 0.05)
                    Stepper("上げ幅：\(String(format: "%.2f", session.trainerSettings.step))×", value: $session.trainerSettings.step, in: 0.01...0.5, step: 0.01)
                    Stepper("\(session.trainerSettings.every)回ごとに上げる", value: $session.trainerSettings.every, in: 1...16)
                } footer: {
                    Text(session.loop == nil
                        ? "ループ範囲がないため、曲全体を繰り返します。"
                        : "選択範囲を繰り返すたびに速度を上げ、目標速度に達した後はその速度で繰り返します。速度を手で変える・ループを解除すると終了します。")
                }
            }
            .navigationTitle("段階練習")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("開始") { session.startTrainer(); dismiss() }
                }
                ToolbarItem(placement: .cancellationAction) { Button("キャンセル") { dismiss() } }
            }
        }
    }
}
