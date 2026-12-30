import OtoutsushiKit
import SwiftUI
import UIKit

/// The text exports of the desktop, shared through the system share sheet (save to
/// Files, AirDrop, a message, a song-book app): the chord sheet with lyrics, ChordPro,
/// LRC lyrics, and the selected part's TAB or drum TAB.
struct ExportMenu: View {
    let session: SongSession
    @State private var shared: SharedFile?
    @State private var failure: String?

    struct SharedFile: Identifiable {
        let url: URL
        var id: URL { url }
    }

    var body: some View {
        let p = session.project
        Menu {
            Button("コード譜・歌詞 (.txt)") { share("コード譜", "txt") { session.naming.chordSheetText() } }
                .disabled(p.chords.isEmpty && p.lyrics.isEmpty)
            Button("ChordPro (.cho)") { share("", "cho") { session.naming.chordProText() } }
                .disabled(p.chords.isEmpty && p.lyrics.isEmpty)
            Button("歌詞 (.lrc)") { share("", "lrc") { try TextExport.lrc(p) } }
                .disabled(Timeline.sortedLyrics(p).isEmpty)
            if let track = session.track, track.instrument != .vocals {
                let drums = track.instrument == .drums
                Button(drums ? "ドラム譜 (.txt)：\(track.name)" : "TAB譜 (.txt)：\(track.name)") {
                    share(drums ? "ドラム譜" : "TAB譜", "txt") {
                        try drums ? TextExport.drumTab(p, track: track) : TextExport.asciiTab(p, track: track)
                    }
                }
            }
        } label: {
            Label("書き出し", systemImage: "square.and.arrow.up")
        }
        .accessibilityIdentifier("export")
        .sheet(item: $shared) { file in
            ActivityView(items: [file.url]).ignoresSafeArea()
        }
        .alert("書き出せません", isPresented: Binding(get: { failure != nil }, set: { if !$0 { failure = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(failure ?? "") }
    }

    private func share(_ kind: String, _ ext: String, _ make: () throws -> String) {
        do {
            let text = try make()
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent("exports-\(UUID().uuidString)")
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let base = ExportMenu.fileName(session.project.title)
            let url = folder.appendingPathComponent((kind.isEmpty ? base : "\(base)（\(kind)）") + ".\(ext)")
            try Data(text.utf8).write(to: url, options: .atomic)
            shared = SharedFile(url: url)
        } catch {
            failure = error.localizedDescription
        }
    }

    static func fileName(_ title: String) -> String {
        let banned = CharacterSet(charactersIn: "/\\:*?\"<>|").union(.controlCharacters)
        let cleaned = String(title.unicodeScalars.map { banned.contains($0) ? "_" : Character($0) }).trimmingCharacters(in: .whitespaces)
        return cleaned.isEmpty ? "曲" : String(cleaned.prefix(80))
    }
}

struct ActivityView: UIViewControllerRepresentable {
    let items: [Any]
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: items, applicationActivities: nil)
    }
    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
