// swift-tools-version:5.9
// The Mac app's shell (docs/mac-app.md), built by mac/build.sh, which makes the whole app around it.
//
// Sparkle (docs/releasing.md, “Updates”) is its release, pinned by its hash and unpacked into .cache/sparkle by
// mac/sparkle.sh, which build.sh and check.sh run first: run it once before `swift build` or `swift test` by hand. Not
// fetched by swift-package, which would ask the keychain for a saved GitHub login.
import PackageDescription

let package = Package(
    name: "Leadertape",
    platforms: [.macOS(.v14)],
    targets: [
        .binaryTarget(name: "Sparkle", path: ".cache/sparkle/Sparkle.xcframework"),
        .executableTarget(
            name: "Leadertape", dependencies: ["Sparkle"], path: "Sources/Leadertape",
            // Sparkle.framework goes in the app's Contents/Frameworks (build.sh copies it there).
            linkerSettings: [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks"])]),
        // `swift test` (mac/check.sh runs it): what the shell works out on its own, from what the engine sends.
        .testTarget(name: "LeadertapeTests", dependencies: ["Leadertape"], path: "Tests/LeadertapeTests"),
    ]
)
