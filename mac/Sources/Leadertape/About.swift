// About Leadertape (docs/mac-app-plan.md, B9): AppKit's own panel, with the icon, the version and the copyright as
// Info.plist has them, and below them the line that says what Leadertape is and "Acknowledgements": a link that
// opens, in Finder, the licences of everything in the app (Contents/Resources/licences, gathered by mac/build.sh,
// with a README.txt saying what's what).

import AppKit

extension AppDelegate {
    @objc func showAbout(_ sender: Any?) {
        NSApp.activate(ignoringOtherApps: true)
        NSApp.orderFrontStandardAboutPanel(options: [.credits: aboutCredits()])
    }
}

/// What the panel shows under the copyright. Without the licences (a build that isn't the bundle), only the line.
func aboutCredits() -> NSAttributedString {
    let centred = NSMutableParagraphStyle()
    centred.alignment = .center
    let plain: [NSAttributedString.Key: Any] = [
        .font: NSFont.systemFont(ofSize: NSFont.smallSystemFontSize),
        .foregroundColor: NSColor.labelColor,
        .paragraphStyle: centred,
    ]
    let credits = NSMutableAttributedString(string: "Rip vinyl into tagged tracks.", attributes: plain)
    let licences = resources.appendingPathComponent("licences", isDirectory: true)
    if FileManager.default.fileExists(atPath: licences.appendingPathComponent("README.txt").path) {
        var link = plain
        link[.link] = licences
        credits.append(NSAttributedString(string: "\n\n", attributes: plain))
        credits.append(NSAttributedString(string: "Acknowledgements", attributes: link))
    }
    return credits
}
