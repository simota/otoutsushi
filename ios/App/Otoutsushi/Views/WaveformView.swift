import OtoutsushiKit
import SwiftUI

/// The recording's waveform with the song's sections as a band, the loop span and the
/// playhead. A tap moves the playhead; a drag selects the span to loop.
struct WaveformView: View {
    let session: SongSession
    @State private var drag: (start: Double, end: Double)?

    var body: some View {
        let p = session.project
        GeometryReader { geo in
            let width = max(1, geo.size.width)
            let time = { (x: CGFloat) in max(0, min(p.durationSec, Double(x / width) * p.durationSec)) }
            let x = { (t: Double) in CGFloat(t / p.durationSec) * width }
            VStack(spacing: 2) {
                SectionBand(session: session, width: width)
                    .frame(height: 18)
                ZStack(alignment: .topLeading) {
                    PeaksView(peaks: p.waveform).equatable()
                    if let loop = drag.map({ TimeSpan(start: min($0.start, $0.end), end: max($0.start, $0.end)) }) ?? session.loop {
                        Rectangle()
                            .fill(Color.orange.opacity(0.25))
                            .overlay(Rectangle().stroke(Color.orange, lineWidth: 1))
                            .frame(width: max(2, x(loop.end) - x(loop.start)))
                            .offset(x: x(loop.start))
                            .allowsHitTesting(false)
                    }
                    Rectangle()
                        .fill(Color.primary)
                        .frame(width: 2)
                        .offset(x: x(session.currentTime) - 1)
                        .allowsHitTesting(false)
                }
                .contentShape(Rectangle())
                .gesture(
                    DragGesture(minimumDistance: 0)
                        .onChanged { g in
                            if abs(g.translation.width) > 6 { drag = (time(g.startLocation.x), time(g.location.x)) }
                        }
                        .onEnded { g in
                            if let d = drag {
                                session.setLoop(dragged: TimeSpan(start: min(d.start, d.end), end: max(d.start, d.end)))
                                if let loop = session.loop { session.seek(to: loop.start) }
                            } else {
                                session.seek(to: time(g.location.x))
                            }
                            drag = nil
                        }
                )
            }
        }
        .accessibilityElement()
        .accessibilityLabel("波形")
        .accessibilityValue("\(Theory.timeLabel(session.currentTime)) / \(Theory.timeLabel(p.durationSec))")
        .accessibilityAdjustableAction { direction in
            session.skip(direction == .increment ? 5 : -5)
        }
        .accessibilityHint("上下にスワイプで5秒移動します")
    }
}

/// The song's form, tapped to jump to a section.
struct SectionBand: View {
    let session: SongSession
    let width: CGFloat

    var body: some View {
        let p = session.project
        ZStack(alignment: .leading) {
            ForEach(Timeline.sectionSpans(p)) { item in
                let left = CGFloat(item.span.start / p.durationSec) * width
                let w = max(2, CGFloat(item.span.length / p.durationSec) * width - 1)
                Button { session.seek(to: item.span.start) } label: {
                    Text(item.section.label)
                        .font(.caption2)
                        .lineLimit(1)
                        .frame(width: w, height: 18)
                        .background(Color.secondary.opacity(0.18), in: RoundedRectangle(cornerRadius: 3))
                }
                .buttonStyle(.plain)
                .offset(x: left)
                .accessibilityLabel("\(item.section.label)へ移動")
            }
        }
        .frame(width: width, alignment: .leading)
    }
}

/// The loop span in bars: what it covers, moving it by its own length, and clearing it.
struct LoopRow: View {
    @Bindable var session: SongSession
    @Binding var showBars: Bool

    var body: some View {
        HStack(spacing: 10) {
            if let loop = session.loop {
                Button { session.shiftLoop(-1) } label: { Image(systemName: "chevron.left") }
                    .disabled(BarRange.shiftSpan(session.project, loop, direction: -1) == nil)
                    .accessibilityLabel("前の同じ小節数へ")
                Text(BarRange.label(session.project, loop) ?? "\(Theory.timeLabel(loop.start))〜\(Theory.timeLabel(loop.end))")
                    .font(.footnote.monospacedDigit())
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                Button { session.shiftLoop(1) } label: { Image(systemName: "chevron.right") }
                    .disabled(BarRange.shiftSpan(session.project, loop, direction: 1) == nil)
                    .accessibilityLabel("次の同じ小節数へ")
                Spacer()
                Button { session.loop = nil } label: { Label("ループ解除", systemImage: "xmark.circle") }
                    .labelStyle(.iconOnly)
            } else {
                Text("波形をドラッグしてループ範囲を選択").font(.footnote).foregroundStyle(.secondary)
                Spacer()
            }
            Button { showBars = true } label: { Label("小節で選ぶ", systemImage: "number") }
                .labelStyle(.iconOnly)
        }
        .frame(minHeight: 32)
    }
}

/// Choosing the loop by measure numbers, and snapping drags to bar lines.
struct BarPickerView: View {
    @Bindable var session: SongSession
    @Environment(\.dismiss) private var dismiss
    @State private var first = 1
    @State private var last = 4
    @State private var failed = false

    var body: some View {
        let range = BarRange.measureRange(session.project) ?? (first: 1, last: 1)
        NavigationStack {
            Form {
                Stepper("開始：\(first)小節", value: $first, in: range.first...range.last)
                Stepper("終了：\(last)小節", value: $last, in: range.first...range.last)
                Toggle("ドラッグを小節線に合わせる", isOn: $session.snapToBars)
                if failed { Text("開始は終了より前の小節にしてください").foregroundStyle(.red) }
            }
            .navigationTitle("小節で選ぶ")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("選択") {
                        if session.loopMeasures(first: first, last: last) { dismiss() } else { failed = true }
                    }
                }
                ToolbarItem(placement: .cancellationAction) { Button("閉じる") { dismiss() } }
            }
            .onAppear {
                if let loop = session.loop, let m = BarRange.spanMeasures(session.project, loop) {
                    first = m.first
                    last = m.last
                } else {
                    first = range.first
                    last = min(range.last, range.first + 3)
                }
            }
        }
    }
}

/// The waveform's bars, drawn again only when the song changes.
struct PeaksView: View, Equatable {
    let peaks: [Double]

    var body: some View {
        Canvas { context, size in
            guard !peaks.isEmpty else { return }
            let mid = size.height / 2
            var path = Path()
            let step = size.width / CGFloat(peaks.count)
            for (i, peak) in peaks.enumerated() {
                let h = max(1, CGFloat(peak) * mid)
                path.addRect(CGRect(x: CGFloat(i) * step, y: mid - h, width: max(1, step * 0.8), height: 2 * h))
            }
            context.fill(path, with: .color(.accentColor.opacity(0.55)))
        }
    }
}
