// One Leadertape at a time for each person on the Mac (issue vinylrip#140). Info.plist doesn't set
// LSMultipleInstancesProhibited, which would also keep a second user account from opening Leadertape while it's open
// in this one: each account runs its own, with its own engine, port, token and folders. For one account, Launch
// Services sends a second launch to the Leadertape already running, but not a copy elsewhere (an older one in
// Applications and a newer one in Downloads) or one opened with `open -n`: those would start a second engine on the
// same rips and settings. So a launch that finds another Leadertape running for this user (NSRunningApplication only
// sees this user's) starts nothing of its own, no window, no engine, no Dock icon: it hands that one whatever it was
// asked to open, as Launch Services would, brings it forward, and quits. Under LEADERTAPE_UNSEEN (mac/check.sh) it
// brings nothing forward, and it never writes the info file.

import AppKit

/// Another Leadertape running for this user, found as this one starts, or nil.
let otherCopy: NSRunningApplication? = {
    let me = ProcessInfo.processInfo.processIdentifier
    return NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "app.leadertape")
        .first { $0.processIdentifier != me && !$0.isTerminated }
}()

/// What this launch was asked to open, to be handed to the other copy.
var handingOver: [URL] = []

extension AppDelegate {
    /// Called once launched, if there's another copy: the files go to it, as a second launch's would through Launch
    /// Services, then this one quits. With none, it's opened again, as from the Dock: its window comes forward.
    func handOver(to other: NSRunningApplication) {
        note("--- launched, \(Bundle.main.bundlePath), \(appVersion): Leadertape is running already (pid "
             + "\(other.processIdentifier), \(other.bundleURL?.path ?? "?")), so this one hands it "
             + (handingOver.isEmpty ? "nothing to open" : handingOver.map(\.path).joined(separator: ", "))
             + " and quits")
        guard let at = other.bundleURL else { return NSApp.terminate(nil) }
        let how = NSWorkspace.OpenConfiguration()
        how.activates = !unseen
        NSWorkspace.shared.open(handingOver, withApplicationAt: at, configuration: how) { running, error in
            note(error.map { "not handed over: \($0.localizedDescription)" }
                 ?? "handed over to pid \(running?.processIdentifier ?? 0)")
            DispatchQueue.main.async { NSApp.terminate(nil) }
        }
    }
}
