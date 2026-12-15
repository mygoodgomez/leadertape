// The app's switches (docs/mac-app.md, “The app's switches”), as Settings › General › The app shows them (`AppSwitch`
// in web/src/host.ts): "Menu bar", "Dock progress" and "Check for updates automatically". The page switches them with
// `setAppSwitch`, and finds them in `window.leadertapeHost.switches` as it loads. They're kept in the app's
// preferences (`Kept["Switches"]`), here, for the menu bar item, the Dock's progress and updates to
// obey: `appSwitches[.menuBar]` says whether one is on, and `appSwitches.observe(.menuBar) { on in … }` hears it change.
//
// There's no "Open Leadertape at login". Decision (13 December 2026): taken out, as there's no need for it and it
// could only complicate things. Not to be added back. What an older build kept of it is dropped at launch.
//
// For mac/check.sh (a launch with LEADERTAPE_SHELL_INFO, of a build for checks: main.swift), SIGUSR2 has the shell run
// JavaScript in the page: `eval` in `<info file>.do`, a JSON object, whose result (a string) goes into the info file
// with the object's `n`, as `in_page: {n, said}`. Or, with `press` instead of `eval`, the shell presses that item of
// the menu bar item's menu (MenuBar.swift): `said` is what's wrong, or "" once it's pressed. With `front` (true or
// false), the shell pretends Leadertape is, or isn't, the active app with its window on the screen, where it holds
// notifications back (Notifications.swift). With `answer`, the shell presses that button on the sheet asking to be
// moved into Applications (Applications.swift): `said` as for `press`. With `update`, "check" or "background", the shell
// checks for updates, as Check for Updates… or as a check by itself (Updates.swift); with "press:TITLE", it presses the
// button of that title in Sparkle's windows, a launch that's seen (`said` as for `press`). With `appearance`, "light"
// or "dark", the whole app is drawn so, as if the Mac were (for screenshots). With `fromHere`, {name: true or false},
// the shell sets those switches itself, as Sparkle's question answered does (`switchedFromHere`). (The object can
// carry more for Finder.swift: it says.)

import AppKit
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
        // On: updates carry the fixes, and a Mac app checks unless told not to. Not kept until it's
        // switched, so Sparkle can still ask once, as Mac apps do (`chosen`).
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
        all["open_at_login"] = nil              // an older build's (see the top of this file)
        for name in AppSwitch.allCases { all[name.rawValue] = self[name] }
        return all
    }

    /// `fn`, with its value, each time the switch changes.
    func observe(_ name: AppSwitch, _ fn: @escaping (Bool) -> Void) {
        heard[name, default: []].append(fn)
    }

    /// What an older build kept that's gone: open at login.
    func dropOld() {
        guard kept["open_at_login"] != nil else { return }
        kept["open_at_login"] = nil
        note("dropped the switch open_at_login, which an older build kept")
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

/// What mac/check.sh has had run in the page, and what it gave back.
private var inPage: [String: Any] = [:]
/// The page's `appSwitch` event (web/src/host.ts): a switch the shell set itself.
func switchedEvent(_ name: AppSwitch, _ on: Bool) -> [String: Any] { ["switch": name.rawValue, "on": on] }

private var checkSignal: DispatchSourceSignal?
/// The switches the menu bar item, the Dock and updates have heard change, in a launch for a check: that they would.
private var checkHeard: [String] = []

extension AppDelegate {
    /// Called once at launch.
    func followSwitches() {
        appSwitches.dropOld()
        guard keepsNothing, let infoFile else { return }
        for name in AppSwitch.allCases {
            appSwitches.observe(name) { [weak self] on in
                checkHeard.append("\(name.rawValue) \(on ? "on" : "off")")
                self?.writeInfo()
            }
        }
        #if CHECK_HOOKS
        signal(SIGUSR2, SIG_IGN)
        checkSignal = DispatchSource.makeSignalSource(signal: SIGUSR2, queue: .main)
        checkSignal?.setEventHandler { [weak self] in self?.doForCheck(infoFile + ".do") }
        checkSignal?.resume()
        #endif
    }

    /// The page's `setAppSwitch`.
    func setSwitch(_ name: String, _ on: Bool) {
        appSwitches.set(name, on)
        putPageScript()
        writeInfo()
    }

    /// A switch set by the shell itself (Sparkle's question answered: Updates.swift), as if the person had: kept, told
    /// to what follows it, and given to the page, at once (Settings, if it's showing, shows it: issue #16) and as it
    /// loads again.
    func switchedFromHere(_ name: AppSwitch, _ on: Bool) {
        setSwitch(name.rawValue, on)
        send("appSwitch", switchedEvent(name, on))
    }

    /// What the shell puts in the page as it loads (`pageScript`): the switches and the rest as they are now, so a page
    /// loaded again has them too.
    func putPageScript() {
        let scripts = web.configuration.userContentController
        scripts.removeAllUserScripts()
        scripts.addUserScript(WKUserScript(
            source: pageScript(switches: appSwitches.all, microphone: microphoneNow(), token: engine.token),
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
    }

    /// What goes into the shell's info file for mac/check.sh.
    func switchesInfo() -> [String: Any] {
        ["values": appSwitches.all, "heard": checkHeard, "in_page": inPage]
    }

    #if CHECK_HOOKS
    /// mac/check.sh's SIGUSR2: see the top of this file. Only in a build for checks (main.swift).
    func doForCheck(_ file: String) {
        guard let data = FileManager.default.contents(atPath: file),
              let what = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return note("SIGUSR2, and nothing to do in \(file)")
        }
        let n = (what["n"] as? NSNumber)?.intValue ?? 0
        if let title = what["press"] as? String {
            inPage = ["n": n, "said": menuBar.press(title)]
            return writeInfo()
        }
        if let button = what["answer"] as? String {     // the sheet asking to be moved (Applications.swift)
            inPage = ["n": n, "said": answerPlacement(button)]
            return writeInfo()
        }
        if let front = what["front"] as? Bool { notices.pretendFront = front }
        if let set = what["fromHere"] as? [String: Bool] {   // as Sparkle's question answered sets a switch
            for (name, on) in set { if let name = AppSwitch(rawValue: name) { switchedFromHere(name, on) } }
        }
        if let look = what["appearance"] as? String {        // the whole app's, Sparkle's windows too, for a screenshot
            NSApp.appearance = NSAppearance(named: look == "dark" ? .darkAqua : .aqua)
        }
        switch what["update"] as? String {              // (Updates.swift)
        case "check": updates.check()
        case "background": updates.checkInBackground()
        case let press? where press.hasPrefix("press:"):
            inPage = ["n": n, "said": updates.press(String(press.dropFirst(6)))]
            return writeInfo()
        default: break
        }
        finderForCheck(what, n: n)                 // its `open`, `drop` and `menu` (Finder.swift)
        guard let script = what["eval"] as? String else {
            inPage = ["n": n, "said": NSNull()]
            return writeInfo()
        }
        web.evaluateJavaScript(script) { [weak self] result, error in
            inPage = ["n": n, "said": (result as? String) ?? error.map { "error: \($0.localizedDescription)" } ?? NSNull()]
            self?.writeInfo()
        }
    }
    #endif
}
