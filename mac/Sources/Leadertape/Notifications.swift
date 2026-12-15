// Notifications (docs/mac-app-plan.md, B4): each the engine sends, `{"t": "notify", "kind", "text", "rip"}`, shown
// by macOS in Leadertape's name, with its icon. The words are the engine's, as they are; the shell only knows where
// clicking one goes: the rip it's about (`#/rip/<id>`, web/src/nav.ts), or Rips when it's about none (the test
// notification).
//
// None while Leadertape is in front: the active app, with its window open, on the screen and not in the Dock, where
// the page shows what happened. Only the test notification (Settings' "Send a test notification", kind `test`) shows all the same.
//
// macOS asks the person once whether Leadertape may notify. Not at launch: the first time a notification would be
// shown, or when the page asks (Settings › Notifications, as "Show system notifications" is switched on). Refused,
// nothing is shown, and the page says so there (A5's `notifications`).
//
// A launch by mac/check.sh (LEADERTAPE_SHELL_INFO) never asks and never shows one: what it would have shown is
// written into the info file (`notified`) instead, and SIGUSR1 acts as a click on the last of them (`clicked`). Those
// held back as Leadertape was in front are written there too (`held`, with why). Such a launch is in front only when
// the `.do` file says to pretend it is (`front`, Switches.swift): it isn't meant to be the active app, but someone at
// the Mac can make it so, and a check's answer mustn't hang on that.

import AppKit
import UserNotifications

final class Notices: NSObject, UNUserNotificationCenterDelegate {
    private unowned let app: AppDelegate
    /// Each notification handed to macOS (or, in a check, that would have been): kind, title, body, rip and where
    /// clicking it goes.
    private(set) var notified: [[String: Any]] = []
    /// Each held back as Leadertape was in front, and why.
    private(set) var held: [[String: Any]] = []
    /// The last one clicked, and where the page was after (a check's).
    private(set) var clicked: [String: Any]?
    /// For mac/check.sh: as if Leadertape were the active app with its window on the screen.
    var pretendFront = false
    /// Where the page should go once it's shown: a notification clicked while it wasn't.
    private var goTo: String?
    /// While macOS is asking the person: the notifications to show if they say yes, and who else waits for the answer.
    private var asking = false
    private var waiting: [UNNotificationRequest] = []
    private var whenAnswered: [(Bool) -> Void] = []
    private var usr1: DispatchSourceSignal?

    init(app: AppDelegate) {
        self.app = app
    }

    private var center: UNUserNotificationCenter { .current() }

    /// From launch: a click on one of ours, even one from before this launch, comes here.
    func start() {
        // Whether Leadertape is the active app, in its log, for why a notification was held back or not.
        for (name, said) in [(NSApplication.didBecomeActiveNotification, "the active app"),
                             (NSApplication.didResignActiveNotification, "not the active app")] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { _ in note("Leadertape is \(said)") }
        }
        guard !keepsNothing else {
            #if CHECK_HOOKS                     // (only in a build for checks: main.swift)
            signal(SIGUSR1, SIG_IGN)
            usr1 = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
            usr1?.setEventHandler { [weak self] in
                guard let self, let last = self.notified.last?["hash"] as? String else { return }
                note("SIGUSR1: as if the last notification were clicked")
                self.open(last)
            }
            usr1?.resume()
            #endif
            return
        }
        center.delegate = self
    }

    /// A `notify` line from the engine.
    func show(_ line: [String: Any]) {
        guard let text = line["text"] as? String, !text.isEmpty else { return }
        let kind = line["kind"] as? String ?? "?"
        let rip = line["rip"] as? String
        let hash = rip.flatMap { id in
            id.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }) ? "#/rip/\(id)" : nil
        } ?? "#/rips"
        if kind != "test", let why = inFront() {
            held.append(["kind": kind, "body": text, "rip": rip ?? NSNull(), "why": why])
            app.writeInfo()
            return note("notification not shown, as \(why): \(text)")
        }
        let content = UNMutableNotificationContent()
        content.title = "Leadertape"
        content.body = text
        content.userInfo = ["hash": hash]
        notified.append(["kind": kind, "title": content.title, "body": text, "rip": rip ?? NSNull(), "hash": hash])
        if keepsNothing {
            app.writeInfo()
            return note("notification not shown (a check): \(text) → \(hash)")
        }
        let request = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        if asking { return waiting.append(request) }
        center.getNotificationSettings { settings in
            DispatchQueue.main.async {
                switch settings.authorizationStatus {
                case .notDetermined:
                    self.waiting.append(request)
                    self.ask()
                case .denied:
                    note("notification not shown: switched off for Leadertape in System Settings")
                default:
                    self.post(request)
                }
            }
        }
    }

    /// Why there's no need for a notification, if there's none: Leadertape is the active app, and its window is open,
    /// on the screen and not in the Dock, where what happened shows.
    private func inFront() -> String? {
        if keepsNothing { return pretendFront ? "Leadertape is in front (a check pretending it is)" : nil }
        guard NSApp.isActive, let window = app.window, window.isVisible, !window.isMiniaturized,
              window.occlusionState.contains(.visible) else { return nil }
        return "Leadertape is in front, its window on the screen"
    }

    private func post(_ request: UNNotificationRequest) {
        center.add(request) { error in
            if let error { note("notification not shown: \(error.localizedDescription)") }
        }
    }

    /// macOS asks the person, once (after that, it only says what they answered), and one question at a time: then
    /// whatever was waiting is shown, or let go.
    private func ask(then: @escaping (Bool) -> Void = { _ in }) {
        whenAnswered.append(then)
        guard !asking else { return }
        asking = true
        note("asking macOS whether Leadertape may notify")
        center.requestAuthorization(options: [.alert, .sound]) { ok, error in
            DispatchQueue.main.async {
                note("notifications: \(ok ? "allowed" : "refused")\(error.map { " (\($0.localizedDescription))" } ?? "")")
                let requests = self.waiting, then = self.whenAnswered
                self.asking = false
                self.waiting = []
                self.whenAnswered = []
                if ok { requests.forEach(self.post) }
                then.forEach { $0(ok) }
            }
        }
    }

    /// The page's `notifications`: whether macOS lets Leadertape notify, `allowed`, `denied` or `unasked`. With
    /// `ask` (Show system notifications, switched on), macOS asks the person first if it hasn't yet, and the answer
    /// is theirs. A check never asks.
    func answer(_ id: Int?, ask: Bool) {
        center.getNotificationSettings { settings in
            DispatchQueue.main.async {
                let now: String
                switch settings.authorizationStatus {
                case .denied: now = "denied"
                case .notDetermined: now = "unasked"
                default: now = "allowed"           // authorized, provisional, ephemeral
                }
                guard ask, now == "unasked" else { return self.app.answer(id, now) }
                if keepsNothing {
                    note("notifications not asked for (a check)")
                    return self.app.answer(id, now)
                }
                self.ask { _ in self.answer(id, ask: false) }        // as macOS has it now
            }
        }
    }

    /// The page is shown: where a notification clicked before then goes.
    func pageReady() {
        if let hash = goTo { open(hash) }
    }

    /// A notification clicked: the window to the front, at what it's about.
    private func open(_ hash: String) {
        if app.window.isMiniaturized { app.window.deminiaturize(nil) }
        if unseen {
            app.window.orderFront(nil)          // mac/check.sh's: back on the screen, still unseen, taking no focus
        } else {
            NSApp.activate(ignoringOtherApps: true)
            app.window.makeKeyAndOrderFront(nil)
        }
        guard app.screen == "page" else {
            goTo = hash                    // the launch screen, or the engine stopped: once the page is there
            return
        }
        goTo = nil
        app.send("navigate", ["hash": hash])
        guard keepsNothing else { return }
        app.web.evaluateJavaScript("location.hash") { [weak self] page, _ in
            guard let self else { return }
            self.clicked = ["hash": hash, "page": page as? String ?? NSNull(), "front": self.app.window.isKeyWindow]
            self.app.writeInfo()
        }
    }

    // MARK: UNUserNotificationCenterDelegate

    /// While Leadertape is in front, too: macOS shows one only if asked to here (B0's eighth answer).
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .list])
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        let hash = response.notification.request.content.userInfo["hash"] as? String ?? "#/rips"
        DispatchQueue.main.async {
            note("notification clicked: \(hash)")
            self.open(hash)
            done()
        }
    }
}
