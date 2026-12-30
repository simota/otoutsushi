import OtoutsushiKit
import SwiftUI

/// Storage used by the songs and the trash, emptying the trash, the sample song, and
/// what the phone app does and does not do compared with the desktop.
struct SettingsView: View {
    @Environment(LibraryModel.self) private var library
    @Environment(\.dismiss) private var dismiss
    @State private var usage: (songs: Int, trash: Int)?
    @State private var confirmEmpty = false
    @State private var message: String?

    var body: some View {
        NavigationStack {
            Form {
                Section("保存先") {
                    LabeledContent("曲", value: usage.map { bytes($0.songs) } ?? "…")
                    LabeledContent("ごみ箱", value: usage.map { bytes($0.trash) } ?? "…")
                    Button("ごみ箱を空にする", role: .destructive) { confirmEmpty = true }
                        .disabled((usage?.trash ?? 0) == 0)
                    Text("曲は「ファイル」アプリの「このiPhone内」→「Otoutsushi」→「Songs」にあり、フォルダごとMacへ戻せます。")
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Section("サンプル") {
                    Button("サンプル曲を追加") {
                        Task {
                            do {
                                let lib = library.library
                                try await Task.detached { try SampleSong.write(into: lib) }.value
                                await library.refresh()
                                message = "サンプル曲を追加しました"
                            } catch {
                                message = error.localizedDescription
                            }
                        }
                    }
                }
                Section {
                    Text("""
                    iPhone版は、デスクトップ版で採譜した曲を持ち歩いて練習するためのアプリです。パートごとの音量・ミュート・ソロ、速度とキーの変更、ループと段階練習、メトロノーム、プレイリストの連続再生、コード譜・歌詞・TAB譜の表示とテキストの書き出しができます。

                    音源分離・採譜・歌詞認識はデスクトップ版で行います（大きな学習モデルとPythonの実行環境が必要なため、この端末では実行しません）。iPhoneで取り込んだ音声は未解析の曲として保存され、フォルダをMacへ移すとデスクトップ版で採譜できます。
                    """)
                    .font(.footnote)
                } header: { Text("iPhone版について") }
                if let message { Section { Text(message) } }
            }
            .navigationTitle("設定")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("閉じる") { dismiss() } } }
            .task { usage = await library.storage() }
            .confirmationDialog("ごみ箱を空にしますか？", isPresented: $confirmEmpty, titleVisibility: .visible) {
                Button("空にする", role: .destructive) {
                    Task {
                        let freed = await library.emptyTrash()
                        message = "\(bytes(freed))を解放しました"
                        usage = await library.storage()
                    }
                }
            } message: { Text("削除した曲は元に戻せなくなります。") }
        }
    }

    func bytes(_ n: Int) -> String {
        ByteCountFormatter.string(fromByteCount: Int64(n), countStyle: .file)
    }
}
