// Updates (docs/releasing.md, “Updates”), by Sparkle 2: Leadertape › Check for Updates…, and a check by itself once a
// day (Info.plist's SUScheduledCheckInterval: at launch when a day has gone by since the last, then a day after) while
// "Check for updates automatically" is on. A newer version is shown in Sparkle's window, with what's new (the
// newest entry of CHANGELOG.md, in the feed) and "Install Update"; nothing is installed without it (Info.plist's
// SUAllowsAutomaticUpdates and SUAutomaticallyUpdate are off). Sparkle downloads it, checks its EdDSA signature
// against Info.plist's SUPublicEDKey (and the feed's own), and Apple's, replaces the app and opens it again.
//
// - **The switch and Sparkle's setting are one.** Once the person has switched "Check for updates automatically"
//   (`appSwitches.chosen`), Sparkle's automatic checks follow it, from launch and as it's switched; until then Sparkle
//   asks once, at the second launch, as Mac apps do, and the answer sets the switch.
// - **Never in the middle of something.** While the engine says something's running (its `activity` lines' `busy`:
//   a recording, an ID or a make, as /api/activity has it), an update a check by itself finds waits, and nothing is
//   shown until it's over: then Sparkle's window comes. "Install Update" (then "Install and Relaunch") while something
//   runs downloads it, then says why it waits, in the engine's words (/api/activity's `quit` heading, as quitting
//   asks), and so does Check for Updates… meanwhile; it's installed, and Leadertape opened again, once that's over.
//   Quitting meanwhile asks as ever (Quitting.swift); once Leadertape has quit, Sparkle's installer, which was waiting
//   for that, installs it without opening Leadertape again (mac/check.sh sees both).
// - **Nothing is sent** but Sparkle's request for the feed (no system profile: SUEnableSystemProfiling is off).
//
// A launch for mac/check.sh (LEADERTAPE_SHELL_INFO, of a build for checks: main.swift) has no updater, so it never
// writes Sparkle's settings into the person's own preferences: unless it's a copy check.sh made to be updated, with a
// defaults domain of its own (Info.plist's SUDefaultsDomain, not the app's identifier), and a feed
// (LEADERTAPE_UPDATE_FEED). Such a copy is marked (Info.plist's LeadertapeCheckCopy) and refuses any launch that isn't
// a check's (main.swift). A feed elsewhere is harmless anyway: an update is installed only with the EdDSA signature of
// the key in Info.plist, in a feed signed with it too, and, once Leadertape is signed with a Developer ID, Apple's
// signature of the same team.
// Under LEADERTAPE_UNSEEN nothing of Sparkle's is shown: `CheckDriver` writes what would have been into the info file
// (`updates`), says yes to installing, and holds back as the person's window would. SIGUSR2's `<info file>.do` can
// carry `"update": "check"` (Check for Updates…) or `"update": "background"` (a check by itself).

import AppKit
import Sparkle

/// Whether an update goes ahead now, from what the engine says is running: pure, for `swift test`.
final class UpdateWait {
    /// What's running, in the engine's words ("Recording", "ID'ing tracks", "Making files"), or nil for nothing.
    private(set) var busy: String?
    /// An update a check by itself found while something ran: shown once it's over.
    private(set) var held = false
    /// The install the person asked for while something ran: done once it's over.
    private var install: (() -> Void)?
    /// What brings a held update forward.
    var show: () -> Void = {}

    var installWaits: Bool { install != nil }

    /// A check by itself found an update: whether it's shown now. A check the person asked for always is.
    func showsFound(userInitiated: Bool) -> Bool { userInitiated || busy == nil }

    /// It wasn't shown: it waits.
    func hold() { held = true }

    /// The person has seen it (the window came forward), or the session's over.
    func seen() { held = false }

    /// The update is ready to install and open again: whether it waits (then `go` runs once nothing runs).
    func waits(_ go: @escaping () -> Void) -> Bool {
        guard busy != nil else { return false }
        install = go
        return true
    }

    /// A waiting install, to go now: something said it's over (/api/activity, asked again).
    func goNow() {
        let go = install
        install = nil
        go?()
    }

    /// What the engine says is running, as it changes: once nothing is, a waiting install goes, or a held update is
    /// shown.
    func engine(_ now: String?) {
        busy = now
        guard now == nil else { return }
        if install != nil {
            goNow()
        } else if held {
            held = false
            show()
        }
    }
}

/// The switch "Check for updates automatically" and Sparkle's automatic checks, kept the same: pure, for `swift test`.
struct UpdateSwitch {
    /// What the person switched it to, or nil if they never have.
    var chosen: () -> Bool?
    /// The switch set, as if the person had (kept, and told to whatever follows it).
    var setSwitch: (Bool) -> Void
    /// Sparkle's setting changed.
    var setSparkle: (Bool) -> Void

    /// At launch, before Sparkle starts: once chosen, Sparkle follows it, and so never asks.
    func launched() {
        if let chosen = chosen() { setSparkle(chosen) }
    }

    /// Switched in Settings.
    func switched(_ on: Bool) { setSparkle(on) }

    /// Sparkle's setting changed: its question answered, or by the switch (which has it already).
    func sparkleSaid(_ on: Bool) {
        if chosen() != on { setSwitch(on) }
    }
}

/// The waiting words: the engine's heading for what's running, and why the update waits.
func waitingWords(heading: String, version: String) -> (heading: String, text: String) {
    (heading, "The update to Leadertape \(version) waits until that's finished. Then it's installed, and Leadertape opens again.")
}

final class Updates: NSObject, SPUUpdaterDelegate, SPUStandardUserDriverDelegate {
    private unowned let app: AppDelegate
    private(set) var updater: SPUUpdater?
    private var checkDriver: CheckDriver?
    private var standardDriver: SPUStandardUserDriver?
    private var sparkleSetting: NSKeyValueObservation?
    let wait = UpdateWait()
    /// For the info file: what happened, in order (a check's), and the waiting words when shown.
    private(set) var said: [String] = []
    private(set) var waiting: [String: String]?
    private var lastWhy: (heading: String, text: String)?
    private var waitingAlert: NSAlert?
    /// Why there's no updater, if there isn't.
    private(set) var none: String?

    init(app: AppDelegate) {
        self.app = app
    }

    /// A check's feed (LEADERTAPE_UPDATE_FEED): only in a launch for a check.
    private var checkFeed: String? {
        #if CHECK_HOOKS
        keepsNothing ? environment["LEADERTAPE_UPDATE_FEED"].flatMap { $0.isEmpty ? nil : $0 } : nil
        #else
        nil
        #endif
    }

    func say(_ what: String) {
        note("updates: \(what)")
        said.append(what)
        app.writeInfo()
    }

    /// Called once at launch.
    func start() {
        if keepsNothing {
            let domain = Bundle.main.object(forInfoDictionaryKey: "SUDefaultsDomain") as? String
            guard checkFeed != nil, let domain, domain != Bundle.main.bundleIdentifier else {
                none = "a launch for a check, which keeps nothing"
                return note("updates: none (\(none!))")
            }
        }
        let driver: SPUUserDriver
        #if CHECK_HOOKS                         // (CheckDriver says yes to installing: only in a build for checks)
        if unseen {
            let d = CheckDriver(updates: self)
            checkDriver = d
            driver = d
        } else {
            let d = SPUStandardUserDriver(hostBundle: .main, delegate: self)
            standardDriver = d
            driver = d
        }
        #else
        let d = SPUStandardUserDriver(hostBundle: .main, delegate: self)
        standardDriver = d
        driver = d
        #endif
        let updater = SPUUpdater(hostBundle: .main, applicationBundle: .main, userDriver: driver, delegate: self)
        self.updater = updater
        let both = UpdateSwitch(
            chosen: { appSwitches.chosen(.checkForUpdates) },
            setSwitch: { [weak self] on in
                note("updates: Sparkle's question answered: \(on ? "check" : "don't check") automatically")
                self?.app.switchedFromHere(.checkForUpdates, on)
            },
            setSparkle: { on in
                guard updater.automaticallyChecksForUpdates != on else { return }
                updater.automaticallyChecksForUpdates = on
            })
        both.launched()
        appSwitches.observe(.checkForUpdates) { on in both.switched(on) }
        sparkleSetting = updater.observe(\.automaticallyChecksForUpdates, options: [.new]) { _, change in
            guard let on = change.newValue else { return }
            DispatchQueue.main.async { both.sparkleSaid(on) }
        }
        wait.show = { [weak self] in
            guard let self else { return }
            self.say("nothing running: the update shown")
            if let checkDriver = self.checkDriver { checkDriver.showHeld() } else { updater.checkForUpdates() }
        }
        do {
            try updater.start()
            note("updates: from \(updater.feedURL?.absoluteString ?? "?"), checking by itself: "
                 + "\(updater.automaticallyChecksForUpdates ? "yes" : "no"), every \(Int(updater.updateCheckInterval)) s")
        } catch {
            none = error.localizedDescription
            note("updates: Sparkle didn't start: \(error.localizedDescription)")
        }
    }

    /// What the engine says is running, as it changes.
    func engine(_ busy: String?) {
        wait.engine(busy)
    }

    var canCheck: Bool { updater?.canCheckForUpdates ?? false }

    /// Leadertape › Check for Updates…
    func check() {
        guard let updater else { return note("updates: none to check with (\(none ?? "?"))") }
        say("Check for Updates…")
        if wait.installWaits, let words = lastWhy {      // downloaded, and waiting: why, again
            return tellWhy(words)
        }
        updater.checkForUpdates()
    }

    /// mac/check.sh's: a check by itself, as the day's would be.
    func checkInBackground() {
        guard let updater else { return note("updates: none to check with (\(none ?? "?"))") }
        say("a check by itself")
        updater.checkForUpdatesInBackground()
    }

    /// mac/check.sh's, in a launch that's seen (Sparkle's own windows): the button of that title pressed, in whichever
    /// window has it. What's wrong, or "".
    func press(_ title: String) -> String {
        func buttons(_ view: NSView) -> [NSButton] {
            if let button = view as? NSButton { return [button] }
            return view.subviews.flatMap(buttons)
        }
        for window in NSApp.windows where window.isVisible {
            if let b = window.contentView.flatMap(buttons)?.first(where: { $0.title == title && $0.isEnabled }) {
                note("updates: pressing “\(title)”, as mac/check.sh asked")
                b.performClick(nil)
                return ""
            }
        }
        return "no button “\(title)”"
    }

    func info() -> [String: Any] {
        ["started": updater != nil, "none": none ?? NSNull(), "said": said, "waiting": waiting ?? NSNull(),
         "held": wait.held, "busy": wait.busy ?? NSNull(),
         "checks_by_itself": updater?.automaticallyChecksForUpdates ?? NSNull()]
    }

    // MARK: SPUUpdaterDelegate

    func feedURLString(for updater: SPUUpdater) -> String? { checkFeed }

    func updater(_ updater: SPUUpdater, didFindValidUpdate item: SUAppcastItem) {
        note("updates: found \(item.displayVersionString) (\(item.versionString))")
    }

    func updaterDidNotFindUpdate(_ updater: SPUUpdater, error: Error) {
        note("updates: none newer (\(error.localizedDescription))")
    }

    func updater(_ updater: SPUUpdater, didAbortWithError error: Error) {
        note("updates: stopped: \(error.localizedDescription)")
    }

    func updater(_ updater: SPUUpdater, failedToDownloadUpdate item: SUAppcastItem, error: Error) {
        note("updates: \(item.displayVersionString) didn't download: \(error.localizedDescription)")
    }

    func updater(_ updater: SPUUpdater, willInstallUpdate item: SUAppcastItem) {
        note("updates: installing \(item.displayVersionString) (\(item.versionString))")
    }

    /// Installing quits Leadertape and opens it again: not while something runs. Then the person is told why, in the
    /// engine's words, and it's done once that's over.
    func updater(_ updater: SPUUpdater, shouldPostponeRelaunchForUpdate item: SUAppcastItem,
                 untilInvokingBlock installHandler: @escaping () -> Void) -> Bool {
        let version = item.displayVersionString
        guard wait.busy != nil, let port = app.engine.port else { return false }
        _ = wait.waits { [weak self] in
            self?.say("nothing running: installing \(version), and opening again")
            self?.endWaitingAlert()
            installHandler()
        }
        say("ready to install \(version), while \(wait.busy ?? "?"): asking the engine")
        app.askEngine(port: port) { [weak self] question in
            guard let self, self.wait.installWaits else { return }
            guard let question else { return self.wait.goNow() }       // over meanwhile
            // Sparkle's "Ready to Install" window, its button pressed, goes: what's shown is why it waits.
            self.standardDriver?.dismissUpdateInstallation()
            self.tellWhy(waitingWords(heading: question["heading"]!, version: version))
        }
        return true
    }

    func updaterWillRelaunchApplication(_ updater: SPUUpdater) {
        note("updates: opening the new version")
    }

    // MARK: SPUStandardUserDriverDelegate: a check by itself, held while something runs (gentle reminders)

    var supportsGentleScheduledUpdateReminders: Bool { true }

    func standardUserDriverShouldHandleShowingScheduledUpdate(_ update: SUAppcastItem, andInImmediateFocus immediateFocus: Bool) -> Bool {
        wait.showsFound(userInitiated: false)
    }

    func standardUserDriverWillHandleShowingUpdate(_ handleShowingUpdate: Bool, forUpdate update: SUAppcastItem,
                                                   state: SPUUserUpdateState) {
        guard !handleShowingUpdate else { return }
        say("found \(update.displayVersionString) by itself, while \(wait.busy ?? "?"): it waits")
        wait.hold()
    }

    func standardUserDriverDidReceiveUserAttention(forUpdate update: SUAppcastItem) {
        wait.seen()
    }

    func standardUserDriverWillFinishUpdateSession() {
        wait.seen()
    }

    // MARK: why it waits

    /// On the window (brought back if it was closed), as quitting asks: under LEADERTAPE_UNSEEN, on the screen but
    /// unseen, and only written into the info file.
    private func tellWhy(_ words: (heading: String, text: String)) {
        endWaitingAlert()
        lastWhy = words
        waiting = ["heading": words.heading, "text": words.text]
        say("it waits: “\(words.heading)” “\(words.text)”")
        let alert = NSAlert()
        alert.messageText = words.heading
        alert.informativeText = words.text
        alert.addButton(withTitle: "OK")
        waitingAlert = alert
        let window = app.window!
        if window.isMiniaturized { window.deminiaturize(nil) }
        if unseen {
            alert.window.alphaValue = 0
            alert.window.ignoresMouseEvents = true
            window.orderFront(nil)
        } else {
            NSApp.unhide(nil)
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
        if window.attachedSheet == nil {
            alert.beginSheetModal(for: window) { [weak self] _ in self?.waitingAlert = nil }
        } else {
            alert.window.makeKeyAndOrderFront(nil)          // a sheet's on the window already: on its own
        }
    }

    private func endWaitingAlert() {
        guard let alert = waitingAlert else { return }
        waitingAlert = nil
        if let sheet = alert.window.sheetParent { sheet.endSheet(alert.window) } else { alert.window.orderOut(nil) }
    }
}

/// For a launch under LEADERTAPE_UNSEEN (mac/check.sh): Sparkle's user driver, showing nothing, saying in the info file
/// what would have been shown, and answering as the person would: yes to installing; no to checking by itself (so a
/// check sees only the checks it asks for). An update a check by itself found while something runs is held back, as
/// the person's window would be, until it's over.
final class CheckDriver: NSObject, SPUUserDriver {
    private unowned let updates: Updates
    private var heldReply: ((SPUUserUpdateChoice) -> Void)?

    init(updates: Updates) {
        self.updates = updates
    }

    func showHeld() {
        let reply = heldReply
        heldReply = nil
        updates.say("Install Update")
        reply?(.install)
    }

    func show(_ request: SPUUpdatePermissionRequest, reply: @escaping (SUUpdatePermissionResponse) -> Void) {
        updates.say("asked whether to check by itself: no")
        reply(SUUpdatePermissionResponse(automaticUpdateChecks: false, sendSystemProfile: false))
    }

    func showUserInitiatedUpdateCheck(cancellation: @escaping () -> Void) {
        updates.say("checking")
    }

    func showUpdateFound(with appcastItem: SUAppcastItem, state: SPUUserUpdateState, reply: @escaping (SPUUserUpdateChoice) -> Void) {
        let found = "found \(appcastItem.displayVersionString) (\(appcastItem.versionString))"
        if updates.wait.showsFound(userInitiated: state.userInitiated) {
            updates.say("\(found), shown: Install Update")
            reply(.install)
        } else {
            updates.say("\(found) by itself, while \(updates.wait.busy ?? "?"): it waits")
            heldReply = reply
            updates.wait.hold()
        }
    }

    func showUpdateReleaseNotes(with downloadData: SPUDownloadData) {}
    func showUpdateReleaseNotesFailedToDownloadWithError(_ error: Error) {}

    func showUpdateNotFoundWithError(_ error: Error, acknowledgement: @escaping () -> Void) {
        updates.say("none newer: \(error.localizedDescription)")
        acknowledgement()
    }

    func showUpdaterError(_ error: Error, acknowledgement: @escaping () -> Void) {
        updates.say("error: \(error.localizedDescription)")
        acknowledgement()
    }

    func showDownloadInitiated(cancellation: @escaping () -> Void) {
        updates.say("downloading")
    }

    func showDownloadDidReceiveExpectedContentLength(_ expectedContentLength: UInt64) {}
    func showDownloadDidReceiveData(ofLength length: UInt64) {}

    func showDownloadDidStartExtractingUpdate() {
        updates.say("checking and unpacking the download")
    }

    func showExtractionReceivedProgress(_ progress: Double) {}

    func showReady(toInstallAndRelaunch reply: @escaping (SPUUserUpdateChoice) -> Void) {
        updates.say("ready: Install and Relaunch")
        reply(.install)
    }

    func showInstallingUpdate(withApplicationTerminated applicationTerminated: Bool, retryTerminatingApplication: @escaping () -> Void) {
        updates.say("installing\(applicationTerminated ? "" : ", once Leadertape has quit")")
    }

    func showUpdateInstalledAndRelaunched(_ relaunched: Bool, acknowledgement: @escaping () -> Void) {
        updates.say("installed\(relaunched ? ", and opened again" : "")")
        acknowledgement()
    }

    /// Check for Updates… while an update waits: brought forward, and the person presses Install Update.
    func showUpdateInFocus() {
        guard heldReply != nil else { return }
        updates.wait.seen()
        updates.say("brought forward")
        showHeld()
    }

    func dismissUpdateInstallation() {
        updates.wait.seen()
        heldReply = nil
    }
}
