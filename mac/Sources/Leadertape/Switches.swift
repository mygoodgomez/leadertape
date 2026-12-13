// The app's switches (docs/mac-app-plan.md, B7), as Settings › General › The app shows them (`AppSwitch` in
// web/src/host.ts). The page switches them with `setAppSwitch`, and finds them in `window.leadertapeHost.switches`
// as it loads.
//
// - "Menu bar", "Dock progress" and "Check for updates automatically" are kept in the app's preferences
//   (`Kept["Switches"]`), here, for the menu bar item (B5), the Dock's progress (B6) and updates (C2) to obey:
//   `appSwitches[.menuBar]` says whether one is on, and `appSwitches.observe(.menuBar) { on in … }` hears it change.
// - "Open Leadertape at login" isn't kept: it's macOS's, as someone can switch it off in System Settings › General ›
//   Login Items. Switched, Leadertape is added to the login items or taken off (`SMAppService.mainApp`), and the page
//   is told what macOS then has, and again whenever that's changed when the window comes back to the front (as for
//   the microphone): the `loginItem` event.
//
// For mac/check.sh (a launch with LEADERTAPE_SHELL_INFO, which keeps nothing of its own):
// - Leadertape is never added to the login items or taken off, nor System Settings opened: the login item is
//   pretended, starting off, and what would have been done is written into the shell's info file.
// - SIGUSR2 has the shell do what `<info file>.do` says, a JSON object, in this order: `macos`, the pretend login
//   item as if changed in System Settings ("on", "off" or "needsApproval"); `front`, what the window coming to the
//   front does; `eval`, JavaScript run in the page, whose result (a string) goes into the info file with the
//   object's `n`, as `in_page: {n, said}`.

import AppKit
import ServiceManagement
import WebKit

/// The switches the app keeps, by the names the page gives them.
enum AppSwitch: String, CaseIterable {
    case menuBar = "menu_bar"
    case dockProgress = "dock_progress"
    case checkForUpdates = "check_for_updates"

    /// What each is until it's switched: as `APP_SWITCHES` in web/src/host.ts.
    var byDefault: Bool {
        switch self {
        case .menuBar, .dockProgress: return true
        // On, as C2 plans it: updates carry the fixes, and a Mac app checks unless told not to. Not kept until it's
        // switched, so C2 can still ask once, as Mac apps do (`chosen`).
        case .checkForUpdates: return true
        }
    }
}

/// The app's switches, as kept in its preferences (only in memory for a launch that keeps nothing).
final class Switches {
    private var heard: [AppSwitch: [(Bool) -> Void]] = [:]
    /// What the page has switched, by name: those it set that this shell doesn't know too (a newer page's).
    private var kept: [String: Bool] {
        get { Kept["Switches"] as? [String: Bool] ?? [:] }
        set { Kept["Switches"] = newValue }
    }

    /// Whether a switch is on.
    subscript(name: AppSwitch) -> Bool { chosen(name) ?? name.byDefault }

    /// What the person switched it to, or nil if they never have.
    func chosen(_ name: AppSwitch) -> Bool? { kept[name.rawValue] }

    /// Every switch, by the page's names, as the page is to show them.
    var all: [String: Bool] {
        var all = kept
        for name in AppSwitch.allCases { all[name.rawValue] = self[name] }
        return all
    }

    /// `fn`, with its value, each time the switch changes.
    func observe(_ name: AppSwitch, _ fn: @escaping (Bool) -> Void) {
        heard[name, default: []].append(fn)
    }

    func set(_ name: String, _ on: Bool) {
        let known = AppSwitch(rawValue: name)
        let was = known.map { self[$0] } ?? kept[name]
        kept[name] = on
        note("switch \(name): \(on ? "on" : "off")")
        if let known, was != on { heard[known]?.forEach { $0(on) } }
    }
}

let appSwitches = Switches()

/// "Open Leadertape at login": the app as one of macOS's login items, as macOS has it.
final class LoginItem {
    /// For a launch that keeps nothing: the login item pretended, and what would have been done to the real one.
    var pretend = "off"
    var would: [String] = []
    var openedLoginItems = 0
    /// What the page was last told.
    var told: String?

    /// As the page names it (`LoginItem` in web/src/host.ts): on, off, or added but waiting for the person to allow it
    /// in System Settings. Not found (this copy of the app isn't one macOS can open at login): off.
    var state: String {
        if keepsNothing { return pretend }
        switch SMAppService.mainApp.status {
        case .enabled: return "on"
        case .requiresApproval: return "needsApproval"
        default: return "off"                 // not registered, not found
        }
    }

    /// Added to the login items, or taken off; nil, or macOS's reason it wouldn't.
    func set(_ on: Bool) -> String? {
        guard on != (state != "off") else { return nil }
        if keepsNothing {
            would.append(on ? "register" : "unregister")
            pretend = on ? "on" : "off"
            note("the login item: would have \(on ? "registered" : "unregistered") (a check)")
            return nil
        }
        do {
            if on { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() }
            note("the login item \(on ? "registered" : "unregistered"): \(state)")
            return nil
        } catch {
            note("the login item couldn't be \(on ? "registered" : "unregistered"): \(error)")
            return error.localizedDescription
        }
    }

    /// System Settings, at General › Login Items.
    func openSettings() {
        if keepsNothing {
            openedLoginItems += 1
            return note("Login Items: would have opened System Settings (a check)")
        }
        SMAppService.openSystemSettingsLoginItems()
    }
}

let loginItem = LoginItem()

/// What mac/check.sh has had run in the page, and what it gave back.
private var inPage: [String: Any] = [:]
private var checkSignal: DispatchSourceSignal?
/// The switches B5, B6 and C2 have heard change, in a launch for a check: that they would.
private var checkHeard: [String] = []

extension AppDelegate {
    /// Called once at launch, once the window is there.
    func followSwitches() {
        // Switched off (or allowed) in System Settings meanwhile: the page is told as the window comes to the front.
        for (name, object) in [(NSApplication.didBecomeActiveNotification, nil), (NSWindow.didBecomeKeyNotification, window)] {
            NotificationCenter.default.addObserver(forName: name, object: object, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.tellLoginItem() }
            }
        }
        guard keepsNothing, let infoFile else { return }
        for name in AppSwitch.allCases {
            appSwitches.observe(name) { [weak self] on in
                checkHeard.append("\(name.rawValue) \(on ? "on" : "off")")
                self?.writeInfo()
            }
        }
        signal(SIGUSR2, SIG_IGN)
        checkSignal = DispatchSource.makeSignalSource(signal: SIGUSR2, queue: .main)
        checkSignal?.setEventHandler { [weak self] in self?.doForCheck(infoFile + ".do") }
        checkSignal?.resume()
    }

    /// The switches as the page names them, open at login as macOS has it.
    func switchValues() -> [String: Bool] {
        var all = appSwitches.all
        all["open_at_login"] = loginItem.state != "off"
        return all
    }

    /// The page's `setAppSwitch`.
    func setSwitch(_ name: String, _ on: Bool) {
        if name == "open_at_login" {
            let refused = loginItem.set(on)
            tellLoginItem(always: true, refused: refused)
        } else {
            appSwitches.set(name, on)
            putPageScript()
            writeInfo()
        }
    }

    /// The page told whether Leadertape opens at login, if that's changed since it was last told (or `always`, after
    /// it was switched: the page shows what was switched until it's told), with macOS's reason if it `refused`.
    func tellLoginItem(always: Bool = false, refused: String? = nil) {
        let now = loginItem.state
        guard screen == "page", always || now != loginItem.told else { return }
        loginItem.told = now
        note("the login item, told the page: \(now)")
        var detail: [String: Any] = ["state": now]
        if let refused { detail["error"] = refused }
        send("loginItem", detail)
        putPageScript()
        writeInfo()
    }

    /// What the shell puts in the page as it loads (`pageScript`): the switches and the rest as they are now, so a page
    /// loaded again has them too.
    func putPageScript() {
        let scripts = web.configuration.userContentController
        scripts.removeAllUserScripts()
        scripts.addUserScript(WKUserScript(
            source: pageScript(switches: switchValues(), microphone: microphoneNow(), loginItem: loginItem.state),
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
    }

    /// What goes into the shell's info file for mac/check.sh.
    func switchesInfo() -> [String: Any] {
        [
            "values": switchValues(), "heard": checkHeard, "login_item": loginItem.state,
            "login_item_told": loginItem.told ?? NSNull(), "login_item_would": loginItem.would,
            "login_items_opened": loginItem.openedLoginItems, "in_page": inPage,
        ]
    }

    /// mac/check.sh's SIGUSR2: see the top of this file.
    func doForCheck(_ file: String) {
        guard let data = FileManager.default.contents(atPath: file),
              let what = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return note("SIGUSR2, and nothing to do in \(file)")
        }
        let n = (what["n"] as? NSNumber)?.intValue ?? 0
        if let state = what["macos"] as? String, ["on", "off", "needsApproval"].contains(state) {
            note("the login item, as if changed in System Settings: \(state) (a check)")
            loginItem.pretend = state
        }
        if what["front"] as? Bool == true { tellLoginItem() }
        guard let script = what["eval"] as? String else {
            inPage = ["n": n, "said": NSNull()]
            return writeInfo()
        }
        web.evaluateJavaScript(script) { [weak self] result, error in
            inPage = ["n": n, "said": (result as? String) ?? error.map { "error: \($0.localizedDescription)" } ?? NSNull()]
            self?.writeInfo()
        }
    }
}
