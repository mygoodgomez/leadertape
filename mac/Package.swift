// swift-tools-version:5.9
// The Mac app's shell (docs/mac-app-plan.md), built by mac/build.sh, which makes the whole app around it.
import PackageDescription

let package = Package(
    name: "Leadertape",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(name: "Leadertape", path: "Sources/Leadertape"),
        // `swift test` (mac/check.sh runs it): what the shell works out on its own, from what the engine sends.
        .testTarget(name: "LeadertapeTests", dependencies: ["Leadertape"], path: "Tests/LeadertapeTests"),
    ]
)
