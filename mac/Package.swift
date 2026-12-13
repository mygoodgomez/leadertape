// swift-tools-version:5.9
// The Mac app's shell (docs/mac-app-plan.md), built by mac/build.sh, which makes the whole app around it.
import PackageDescription

let package = Package(
    name: "Leadertape",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(name: "Leadertape", path: "Sources/Leadertape"),
    ]
)
