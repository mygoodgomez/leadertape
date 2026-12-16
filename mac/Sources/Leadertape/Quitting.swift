// Closing, quitting, sleeping (docs/mac-app.md, “Closing, quitting and sleeping”).
//
// - Closing the window doesn't quit (AppDelegate): the app stays in the Dock, whatever is running carries on, and
//   the Dock icon (or Window › Leadertape) brings the window back where it was.
// - Quitting while something runs asks first, in the engine's words: /api/activity's `quit`, asked for as the app
//   quits, with its heading, its sentence and its two buttons. Logging out and shutting down ask the same, as macOS
//   asks the app to quit first; so does SIGTERM. Then the engine is stopped as it asks to be (Engine.stop).
// - While the engine says something's running (its `activity` lines: a recording, an ID or a make), the Mac doesn't
//   fall asleep by itself and macOS doesn't slow the app down for being in the background (App Nap): one
//   ProcessInfo activity, held while that lasts, named in the engine's words ("Recording"). Closing a laptop's lid
//   still sleeps it.
//
// For mac/check.sh only (a launch with LEADERTAPE_SHELL_INFO, of a build for checks: main.swift), launch arguments:
// - `--answer-quit BUTTON`, given once for each question: the button pressed on it, a second after it's shown.
// - `--close-window`: the window is closed once the page has drawn.
// Under LEADERTAPE_UNSEEN the question is shown and answered as ever, on a window that can't be seen and takes no
// focus: so it's only ever answered by `--answer-quit`.

import AppKit

/// The activity held while the engine is busy.
final class Awake {
    private var held: NSObjectProtocol?
    /// What it's held for, as the engine said it: nil while it isn't.
    private(set) var reason: String?

    func hold(_ busy: String?) {
        guard busy != reason else { return }
        if let held { ProcessInfo.processInfo.endActivity(held) }
        held = busy.map {
            ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .idleSystemSleepDisabled], reason: $0)
        }
        reason = busy
        note(busy.map { "keeping the Mac awake: \($0)" } ?? "letting the Mac sleep")
    }
}

/// Where quitting is: whether a question is on screen, and what's been asked (for mac/check.sh).
final class Quitting {
    var asking = false
    var asked: [[String: String]] = []
    /// The buttons mac/check.sh has the shell press, in turn (`--answer-quit`).
    var answers: [String] = []
    var closeWindow = false

    init() {
        #if CHECK_HOOKS                         // (only in a build for checks: main.swift)
        guard keepsNothing else { return }
        var args = CommandLine.arguments.dropFirst()
        while let arg = args.popFirst() {
            if arg == "--answer-quit", let button = args.popFirst() { answers.append(button) }
            if arg == "--close-window" { closeWindow = true }
        }
        #endif
    }
}

let awake = Awake()
let quitting = Quitting()

/// `block`, on the main thread, after `seconds`: run by the run loop, as it runs while the app waits for the answer to
/// whether it may quit (in its modal panel mode). Not on the main dispatch queue, which isn't served then if what
/// asked to quit was itself run from that queue (SIGTERM's handler, say).
func whileQuitting(after seconds: TimeInterval = 0, _ block: @escaping () -> Void) {
    let timer = Timer(timeInterval: seconds, repeats: false) { _ in block() }
    for mode in [RunLoop.Mode.default, .modalPanel, .eventTracking] { RunLoop.main.add(timer, forMode: mode) }
    CFRunLoopWakeUp(CFRunLoopGetMain())
}

extension AppDelegate {
    /// Called once at launch: what's running keeps the Mac awake; and mac/check.sh's `--close-window`.
    func followTheEngine() {
        engine.onActivity = { [weak self] busy in
            awake.hold(busy)
            self?.updates.engine(busy)                     // an update waits meanwhile (Updates.swift)
            self?.writeInfo()
        }
        guard quitting.closeWindow else { return }
        Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { [weak self] timer in
            guard let self, self.screen == "page" else { return }
            timer.invalidate()
            note("closing the window, as mac/check.sh asked")
            self.window.performClose(nil)
            self.writeInfo()
        }
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if quitting.asking { return .terminateCancel }       // the question on screen answers the first time
        guard engine.running, let port = engine.port else { return .terminateNow }
        quitting.asking = true
        askEngine(port: port) { [self] question in
            guard let question else {
                quitting.asking = false
                return NSApp.reply(toApplicationShouldTerminate: true)
            }
            ask(question)
        }
        return .terminateLater
    }

    /// /api/activity's `quit`: nil when quitting loses nothing, or when the engine doesn't answer within 3 s (then
    /// it's stopped as usual, and a recording is still kept).
    func askEngine(port: Int, then: @escaping ([String: String]?) -> Void) {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/api/activity")!, timeoutInterval: 3)
        request.setValue(engine.token, forHTTPHeaderField: "X-Leadertape-Token")
        URLSession.shared.dataTask(with: request) { data, _, error in
            let answer = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            let quit = answer?["quit"] as? [String: Any]
            let question = quit.flatMap { q -> [String: String]? in
                let words = ["heading", "text", "keep", "quit"].compactMap { k in (q[k] as? String).map { (k, $0) } }
                return words.count == 4 ? Dictionary(uniqueKeysWithValues: words) : nil
            }
            whileQuitting {
                if answer == nil { note("quitting: the engine didn't say what's running (\(error?.localizedDescription ?? "?"))") }
                else if question == nil { note("quitting: nothing running") }
                then(question)
            }
        }.resume()
    }

    /// The engine's question, on the window (brought back if it was closed): its first button keeps going, the
    /// second quits.
    func ask(_ question: [String: String]) {
        note("quitting: asked “\(question["heading"]!)”")
        let alert = NSAlert()
        alert.messageText = question["heading"]!
        alert.informativeText = question["text"]!
        alert.addButton(withTitle: question["keep"]!)              // Return: the one that loses nothing
        let quit = alert.addButton(withTitle: question["quit"]!)
        quit.hasDestructiveAction = true
        let answered = { [self] (response: NSApplication.ModalResponse) in
            let quits = response == .alertSecondButtonReturn
            var said = question
            said["answer"] = question[quits ? "quit" : "keep"]!
            quitting.asked.append(said)
            quitting.asking = false
            if !quits { openAgainAfterQuit = false }      // kept going: "Open Leadertape again" with it
            note("quitting: “\(said["answer"]!)”")
            writeInfo()
            NSApp.reply(toApplicationShouldTerminate: quits)
        }
        if window.isMiniaturized { window.deminiaturize(nil) }
        if unseen {                // mac/check.sh's: back on the screen, still unseen, taking no focus
            alert.window.alphaValue = 0
            alert.window.ignoresMouseEvents = true
            window.orderFront(nil)
        } else {
            NSApp.unhide(nil)
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
        writeInfo()
        if !quitting.answers.isEmpty {
            let button = quitting.answers.removeFirst()
            whileQuitting(after: 1) {
                guard let b = alert.buttons.first(where: { $0.title == button }) else {
                    return note("--answer-quit: no button “\(button)”")
                }
                b.performClick(nil)
            }
        }
        if window.attachedSheet == nil {
            alert.beginSheetModal(for: window, completionHandler: answered)
        } else {
            answered(alert.runModal())       // a panel is open on the window already
        }
    }
}
