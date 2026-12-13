// swift-tools-version:5.9
// The Mac app's shell (docs/mac-app-plan.md). For now B0's spike: built by spike.sh, which makes the whole app.
import PackageDescription

let package = Package(
    name: "Leadertape",
    platforms: [.macOS(.v13)],
    dependencies: [.package(url: "https://github.com/sparkle-project/Sparkle", exact: "2.10.1")],
    targets: [
        .executableTarget(
            name: "Leadertape",
            dependencies: [.product(name: "Sparkle", package: "Sparkle")],
            path: "Sources/Leadertape",
            // Sparkle.framework goes in the app's Contents/Frameworks (spike.sh copies it there).
            linkerSettings: [.unsafeFlags(["-Xlinker", "-rpath", "-Xlinker", "@executable_path/../Frameworks"])]),
    ]
)
