// swift-tools-version:5.9
// The platform-independent core of the iOS app: the project format, music theory, the
// chord sheet, text exports, the mixer's arithmetic and the library. It has no
// dependencies beyond Foundation, so `swift test` runs on Linux as well as on a Mac.
import PackageDescription

let package = Package(
    name: "OtoutsushiKit",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [
        .library(name: "OtoutsushiKit", targets: ["OtoutsushiKit"]),
    ],
    targets: [
        .target(name: "OtoutsushiKit", path: "Sources/OtoutsushiKit"),
        .testTarget(
            name: "OtoutsushiKitTests",
            dependencies: ["OtoutsushiKit"],
            path: "Tests/OtoutsushiKitTests",
            resources: [.copy("Fixtures")]
        ),
    ]
)
