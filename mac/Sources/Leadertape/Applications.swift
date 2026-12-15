// Where the app is running from (issue vinylrip#135). Opened straight from its disk image, or where it was downloaded
// (unzipped in Downloads, say), macOS runs it from a hidden, randomised, read-only copy (App Translocation), and does
// so on every launch until it's moved in the Finder. A copy there, or on the disk image, can't be updated (C2). So at
// launch, before the engine starts and before the microphone is asked for, the shell looks: running from under
// /AppTranslocation/, or from a read-only volume (a disk image), it asks on a sheet, in its own words, for Leadertape
// to be dragged into Applications. “Quit and open Applications” opens Applications in the Finder, shows the Leadertape
// that was opened (the one in Downloads, or on the disk image: not the hidden copy) and quits. “Not now” carries on
// from where it is, and it's asked again at the next launch.
//
// Why it asks, and doesn't move itself as LetsMove did: a copy that macOS stops running from a hidden place is one the
// Finder moved. Moved by the app, it still carries its quarantine, so it would be hidden again at the next launch,
// unless the app took the quarantine off itself; an older Leadertape in Applications is replaced only with macOS's
// "App Management" permission; an Applications that isn't this user's to write to needs an administrator. The Finder
// does all of that already, asking where it has to, and the disk image shows Applications beside Leadertape (C1).
// Doing it again here would be the most delicate code in the shell for a drag the person makes once.
//
// For mac/check.sh (a launch with LEADERTAPE_SHELL_INFO, of a build for checks: main.swift), launch arguments:
// - `--pretend-at PATH`: the app is taken to be running from PATH (whose volume is looked at: mac/check.sh mounts a
//   read-only disk image for one), not from where it is;
// - `--pretend-from PATH`: and, hidden by macOS, to have been opened from PATH (which macOS would otherwise say).
// The sheet is written into the info file (`placement`), with what it would show in the Finder: a check opens no
// Finder window. SIGUSR2's `<info file>.do` (Switches.swift) can carry `"answer": BUTTON`, pressed on it. Under
// LEADERTAPE_UNSEEN the sheet, like the window, is on the screen but can't be seen, and takes no clicks.

import AppKit

/// Where the app is running from, as far as being updated goes.
enum Placement: Equatable {
    /// Somewhere it can be updated: Applications, ~/Applications, a build in dist/.
    case fine
    /// On a read-only volume: a disk image, most likely.
    case diskImage
    /// Run by macOS from a hidden copy (App Translocation) of where it was opened, `from`: that folder, as the page
    /// writes one ("Downloads"), or nil when macOS doesn't say.
    case hiddenCopy(from: String?)

    /// Where `path` is: `readOnly`, whether its volume is; `original`, where macOS says a hidden copy was made from
    /// (nil if it isn't one, or doesn't say), and `originalReadOnly`, whether that's on a read-only volume.
    static func of(path: String, readOnly: Bool, original: String? = nil, originalReadOnly: Bool = false,
                   home: String) -> Placement {
        if path.contains("/AppTranslocation/") {
            guard let original else { return .hiddenCopy(from: nil) }
            // A disk image that's downloaded is quarantined too: what's on it is hidden like the rest.
            if originalReadOnly { return .diskImage }
            return .hiddenCopy(from: folderText((original as NSString).deletingLastPathComponent, home: home))
        }
        return readOnly ? .diskImage : .fine
    }

    /// The sheet's heading and text, or nil when there's nothing to ask.
    var words: (heading: String, text: String)? {
        let then = "Quit, drag Leadertape into Applications and open it from there."
        switch self {
        case .fine: return nil
        case .diskImage:
            return (Placement.heading, "It's running from the disk image, where it can't be updated. \(then)")
        case .hiddenCopy(let from):
            let opened = from.map { "Opened in \($0)" } ?? "Opened where it was downloaded"
            return (Placement.heading, "\(opened), it's run by macOS from a hidden copy that can't be updated. \(then)")
        }
    }

    static let heading = "Move Leadertape into Applications"
    static let quit = "Quit and open Applications"
    static let notNow = "Not now"

    /// For the info file.
    var name: String {
        switch self {
        case .fine: return "fine"
        case .diskImage: return "disk image"
        case .hiddenCopy: return "hidden copy"
        }
    }
}

/// A folder written as the page writes one (`pathText` in web/src/ui.tsx): from the home folder down, or from a disk's
/// name, with " › " between the parts.
func folderText(_ path: String, home: String) -> String {
    let trimmed = path.count > 1 && path.hasSuffix("/") ? String(path.dropLast()) : path
    let top = home.hasSuffix("/") ? String(home.dropLast()) : home
    var rest = trimmed
    if trimmed == top || trimmed.hasPrefix(top + "/") { rest = String(trimmed.dropFirst(top.count)) }
    else if trimmed.hasPrefix("/Volumes/") { rest = String(trimmed.dropFirst("/Volumes".count)) }
    let parts = rest.split(separator: "/")
    return parts.isEmpty ? (rest == "" && trimmed != "/" ? "Home" : "/") : parts.joined(separator: " › ")
}

/// Whether the volume `path` is on is read-only; false if it can't be told (it isn't there).
func onReadOnlyVolume(_ path: String) -> Bool {
    (try? URL(fileURLWithPath: path).resourceValues(forKeys: [.volumeIsReadOnlyKey]))?.volumeIsReadOnly ?? false
}

/// Where macOS made a hidden copy from: `SecTranslocateCreateOriginalPathForURL`, which Security.framework has but
/// doesn't publish, so it's looked up as the app runs. Nil if it isn't there, or `path` isn't a hidden copy.
func translocatedFrom(_ path: String) -> String? {
    typealias Original = @convention(c) (CFURL, UnsafeMutablePointer<Unmanaged<CFError>?>?) -> Unmanaged<CFURL>?
    guard let security = dlopen("/System/Library/Frameworks/Security.framework/Security", RTLD_LAZY),
          let found = dlsym(security, "SecTranslocateCreateOriginalPathForURL") else { return nil }
    let original = unsafeBitCast(found, to: Original.self)
    guard let url = original(URL(fileURLWithPath: path) as CFURL, nil)?.takeRetainedValue() as URL?,
          url.path != path else { return nil }
    return url.path
}

/// The sheet, while it's up, and what came of it (for mac/check.sh).
final class PlacementAsk {
    var alert: NSAlert?
    var info: [String: Any] = [:]
    var pretendAt: String?
    var pretendFrom: String?

    init() {
        #if CHECK_HOOKS                         // (only in a build for checks: main.swift)
        guard keepsNothing else { return }
        var args = CommandLine.arguments.dropFirst()
        while let arg = args.popFirst() {
            if arg == "--pretend-at" { pretendAt = args.popFirst() }
            if arg == "--pretend-from" { pretendFrom = args.popFirst() }
        }
        #endif
    }
}

let placementAsk = PlacementAsk()

extension AppDelegate {
    /// Called once at launch: `then` at once if Leadertape is somewhere it can be updated, and otherwise once “Not now”
    /// is pressed on the sheet asking for it to be moved into Applications.
    func askToBeMoved(then: @escaping () -> Void) {
        let path = placementAsk.pretendAt ?? Bundle.main.bundlePath
        let original = placementAsk.pretendFrom ?? (path.contains("/AppTranslocation/") ? translocatedFrom(path) : nil)
        let placement = Placement.of(path: path, readOnly: onReadOnlyVolume(path), original: original,
                                     originalReadOnly: original.map(onReadOnlyVolume) ?? false,
                                     home: FileManager.default.homeDirectoryForCurrentUser.path)
        placementAsk.info = ["is": placement.name, "path": path, "from": original ?? NSNull()]
        guard let words = placement.words else { return then() }
        note("running from \(path) (\(placement.name)\(original.map { ", opened from \($0)" } ?? "")): asked to be moved")

        let alert = NSAlert()
        alert.messageText = words.heading
        alert.informativeText = words.text
        alert.addButton(withTitle: Placement.quit)                 // Return
        alert.addButton(withTitle: Placement.notNow).keyEquivalent = "\u{1b}"
        placementAsk.alert = alert
        placementAsk.info.merge(["heading": words.heading, "text": words.text,
                                 "buttons": alert.buttons.map(\.title)]) { $1 }
        if unseen {                // mac/check.sh's: on the screen, unseen, taking no clicks
            alert.window.alphaValue = 0
            alert.window.ignoresMouseEvents = true
        }
        writeInfo()
        alert.beginSheetModal(for: window) { [self] response in
            placementAsk.alert = nil
            let quits = response == .alertFirstButtonReturn
            placementAsk.info["answer"] = quits ? Placement.quit : Placement.notNow
            note("asked to be moved: “\(placementAsk.info["answer"]!)”")
            writeInfo()
            guard quits else { return then() }
            // Applications, and the Leadertape to drag into it: where it was opened, not the hidden copy.
            let applications = FileManager.default.urls(for: .applicationDirectory, in: .localDomainMask).first
                ?? URL(fileURLWithPath: "/Applications")
            let opened = original ?? (placement == .diskImage ? path : nil)
            placementAsk.info["shown"] = [applications.path] + (opened.map { [$0] } ?? [])
            writeInfo()
            if keepsNothing {
                note("not shown in the Finder (a check): \((placementAsk.info["shown"] as! [String]).joined(separator: ", "))")
            } else {
                NSWorkspace.shared.open(applications)
                if let opened { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: opened)]) }
            }
            NSApp.terminate(nil)
        }
    }

    /// The `.do` file's `answer`: that button pressed on the sheet, if it's up. What's wrong, or "".
    func answerPlacement(_ button: String) -> String {
        guard let alert = placementAsk.alert else { return "no sheet asking to be moved" }
        guard let b = alert.buttons.first(where: { $0.title == button }) else { return "no button “\(button)”" }
        // A moment later, so what's said is written first: “Quit and open Applications” quits.
        DispatchQueue.main.async { b.performClick(nil) }
        return ""
    }
}
