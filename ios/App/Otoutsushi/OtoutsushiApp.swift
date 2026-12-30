import OtoutsushiKit
import SwiftUI

@main
struct OtoutsushiApp: App {
    @State private var library = LibraryModel(folder: AppLaunch.libraryOverride)

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(library)
                .task { await AppLaunch.prepare(library) }
        }
    }
}

/// Launch options for UI tests: `-uiTestLibrary` starts with a library of the sample song
/// in a temporary folder, so tests never touch the user's songs; `-uiTestEmptyLibrary`
/// leaves that library empty, as on a first run.
enum AppLaunch {
    static var uiTesting: Bool { ProcessInfo.processInfo.arguments.contains("-uiTestLibrary") }
    static var emptyLibrary: Bool { ProcessInfo.processInfo.arguments.contains("-uiTestEmptyLibrary") }

    static var libraryOverride: URL? {
        guard uiTesting else { return nil }
        return FileManager.default.temporaryDirectory.appendingPathComponent("UITestSongs-\(ProcessInfo.processInfo.processIdentifier)")
    }

    @MainActor
    static func prepare(_ library: LibraryModel) async {
        if uiTesting, !emptyLibrary { try? SampleSong.write(into: library.library) }
        await library.refresh()
    }
}

/// A screen pushed on the library.
enum Route: Hashable {
    /// A song, played from `playlist` when it was opened from one.
    case song(URL, playlist: String? = nil, autoplay: Bool = false)
    case playlist(String)
}

struct RootView: View {
    @Environment(LibraryModel.self) private var library
    @State private var path: [Route] = []

    var body: some View {
        NavigationStack(path: $path) {
            LibraryView(open: { path.append($0) })
                .navigationDestination(for: Route.self) { route in
                    switch route {
                    case let .song(root, playlist, autoplay):
                        SongScreen(root: root, playlistID: playlist, autoplay: autoplay, library: library)
                    case let .playlist(id):
                        PlaylistScreen(id: id, open: { path.append($0) })
                    }
                }
        }
    }
}
