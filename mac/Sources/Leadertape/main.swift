// The Mac app's shell (docs/mac-app.md, “The shell”): a window showing the page of an engine it starts itself, the
// bundle's own Python running `leadertape serve --app` (server/shell.py says what that engine does). It knows
// nothing about rips, and never will: it shows, starts, stops and relays.
//
//   main.swift         what's shared, and the start
//   Engine.swift       the engine: started, made ready, stopped; its log
//   AppDelegate.swift  the window and the web view in it, and what happens to them
//   Screens.swift      the launch screen, and the screen for an engine that didn't start or stopped
//   WebView.swift      the web view: the title bar's drag, the right-click menu, the script put in the page
//   Bridge.swift       the page's messages (web/src/host.ts) and the events sent back
//   Menus.swift        the menus
//   About.swift        About Leadertape
//   Quitting.swift     closing the window, quitting (asking first while something runs) and keeping the Mac awake
//   Notifications.swift  the engine's notifications, shown by macOS; clicking one
//   Switches.swift     the app's switches, kept for the menu bar item, the Dock and updates
//   MenuBar.swift      the menu bar item while a record is being recorded: the time, the levels and "Stop Recording"
//   Finder.swift       files from the Finder, the Dock and the window, made rips where they are; Show in Finder
//   Dock.swift         progress on the Dock icon
//   Applications.swift where it's running from: asked to be moved into Applications from the disk image or Downloads
//   OneCopy.swift      one Leadertape for each person: a second launch hands what it opens to the first, and quits
//   Updates.swift      updates, by Sparkle: Check for Updates…, the day's check, never in the middle of something
//
// What it does is noted in ~/Library/Logs/Leadertape/shell.log, and the engine's own output (stderr) goes to
// engine.log beside it. Each is started afresh once it reaches 5 MB. LEADERTAPE_LOGS moves both.
//
// From the environment it's started with:
// - LEADERTAPE_FAKE_INPUT: passed on to the engine as --fake-input (a recording played as if from an interface).
//   On it, the shell doesn't ask for the microphone: nothing is recorded from one.
// The ones marked "for mac/check.sh", and the launch arguments below, are obeyed only by a build for checks: one built
// with the compilation condition CHECK_HOOKS (`mac/build.sh --check-hooks`, as mac/check.sh builds). Without it, the
// code that reads them isn't compiled in, and nor are their names (issue vinylrip#181): any program running as the person
// could otherwise launch Leadertape with them, have the engine's token from the info file, and record through
// Leadertape's microphone permission. mac/install.sh and mac/release.sh never build with it, and refuse an app built
// with it (mac/check-hooks.sh).
//
// - LEADERTAPE_SHELL_INFO, for mac/check.sh: a file the shell writes, as JSON, what's needed to talk to the engine
//   (its port and token, its pid and the shell's) and what the window shows. A launch with it keeps nothing of
//   its own: not the window's place, the page's storage or the app's switches. It shows no notification and never
//   asks macOS whether it may: what it would have shown goes in that file (Notifications.swift).
// - LEADERTAPE_UPDATE_FEED, for mac/check.sh: the feed a launch for a check looks for updates in (Updates.swift).
// - LEADERTAPE_UNSEEN=1, for mac/check.sh: nothing of the app is seen. Its window is on the screen, so WebKit runs
//   the page as for one that's looked at, but wholly transparent, and clicks go through it; it takes no focus, and
//   it has no Dock icon or menu bar of its own, and no menu bar item.
// - Everything else, LEADERTAPE_HOME and the rest included, is passed on to the engine as it is.
//
// And for mac/check.sh, launch arguments that only a launch with LEADERTAPE_SHELL_INFO obeys: Quitting.swift and
// Applications.swift say.

import AppKit

let launchedAt = Date()
let environment = ProcessInfo.processInfo.environment
let logs = environment["LEADERTAPE_LOGS"].map { URL(fileURLWithPath: $0) }
    ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/Leadertape")
let resources = Bundle.main.resourceURL!
let fakeInput = environment["LEADERTAPE_FAKE_INPUT"].flatMap { $0.isEmpty ? nil : $0 }
#if CHECK_HOOKS
let infoFile = environment["LEADERTAPE_SHELL_INFO"].flatMap { $0.isEmpty ? nil : $0 }
let unseen = environment["LEADERTAPE_UNSEEN"] == "1"
#else
/// Never, in a build that isn't for checks (see the top of this file).
let infoFile: String? = nil
let unseen = false
#endif
/// A launch by mac/check.sh: it keeps nothing of its own, so the person's app is left as it was.
let keepsNothing = infoFile != nil
let appVersion = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "?"
let appBuild = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? "?"

/// A log that's started afresh, before it's written to, once it's reached 5 MB.
func freshen(_ file: URL) {
    let size = (try? FileManager.default.attributesOfItem(atPath: file.path)[.size] as? NSNumber)?.intValue ?? 0
    if size >= 5_000_000 { try? FileManager.default.removeItem(at: file) }
}

/// A line in shell.log, with the seconds since launch.
func note(_ text: String) {
    try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
    let line = String(format: "%7.2f  %@\n", Date().timeIntervalSince(launchedAt), text)
    // Appended by the system (O_APPEND), not by seeking to the end first: a second launch handing over to the first
    // (OneCopy.swift) writes to the same log at the same moment, and a seek then a write lets one line overwrite the
    // other's.
    let fd = open(logs.appendingPathComponent("shell.log").path, O_WRONLY | O_APPEND | O_CREAT, 0o644)
    guard fd >= 0 else { return }
    _ = Array(line.utf8).withUnsafeBytes { write(fd, $0.baseAddress, $0.count) }
    close(fd)
}

/// What the shell keeps between launches (UserDefaults), or only in memory for a launch that keeps nothing.
enum Kept {
    private static var memory: [String: Any] = [:]
    static subscript(key: String) -> Any? {
        get { keepsNothing ? memory[key] : UserDefaults.standard.object(forKey: key) }
        set {
            if keepsNothing { memory[key] = newValue }
            else if let newValue { UserDefaults.standard.set(newValue, forKey: key) }
            else { UserDefaults.standard.removeObject(forKey: key) }
        }
    }
}

// A copy mac/check.sh made to be updated (Updates.swift) runs only as a launch for a check: opened any other way (by
// Sparkle opening it again without the check's environment, say), it would use the person's own folders. So it quits
// at once, having touched nothing.
if Bundle.main.object(forInfoDictionaryKey: "LeadertapeCheckCopy") != nil && !keepsNothing { exit(1) }
freshen(logs.appendingPathComponent("shell.log"))
let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
// A launch handing over to the Leadertape already running (OneCopy.swift) never shows a Dock icon.
app.setActivationPolicy(otherCopy != nil ? .prohibited : unseen ? .accessory : .regular)
app.run()
