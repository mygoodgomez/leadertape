// B0's spike (docs/mac-app-plan.md): the smallest app that can be put in front of a turntable. A window with a web
// view showing the page of an engine it starts itself: the bundle's own Python, running `leadertape serve`. What it
// finds out goes to ~/Library/Logs/Leadertape/spike.log, and the engine's output to engine.log beside it.
//
// Spike only, for the questions in the plan: dragging the window by the page's title bar, an audio file dropped on the
// window taken by the shell, File › Open Recording… and File › Test Notification.

import AppKit
import Sparkle
import UserNotifications
import WebKit

let port = 8766
let launchedAt = Date()
let logs = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/Leadertape")
let resources = Bundle.main.resourceURL!
let python = resources.appendingPathComponent("python/bin/python3")
let audioKinds: Set<String> = ["wav", "aif", "aiff", "flac", "mp3"]

/// A line in spike.log, with the seconds since launch.
func note(_ text: String) {
    try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
    let line = String(format: "%7.2f  %@\n", Date().timeIntervalSince(launchedAt), text)
    let file = logs.appendingPathComponent("spike.log")
    if let h = try? FileHandle(forWritingTo: file) {
        h.seekToEndOfFile()
        h.write(line.data(using: .utf8)!)
        try? h.close()
    } else {
        try? line.write(to: file, atomically: true, encoding: .utf8)
    }
}

/// The engine's environment: ffmpeg and ffprobe from the bundle first.
func engineEnvironment() -> [String: String] {
    var env = ProcessInfo.processInfo.environment
    env["PATH"] = resources.appendingPathComponent("bin").path + ":/usr/bin:/bin:/usr/sbin:/sbin"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    return env
}

/// The engine: `python3 -m leadertape serve`, as a child of the app.
final class Engine {
    private var process: Process?

    func start() throws {
        try FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let logFile = logs.appendingPathComponent("engine.log")
        if !FileManager.default.fileExists(atPath: logFile.path) {
            FileManager.default.createFile(atPath: logFile.path, contents: nil)
        }
        let out = try FileHandle(forWritingTo: logFile)
        out.seekToEndOfFile()
        let p = Process()
        p.executableURL = python
        p.arguments = ["-m", "leadertape", "serve", "--port", String(port)]
        p.environment = engineEnvironment()
        p.standardOutput = out
        p.standardError = out
        p.terminationHandler = { p in note("engine exited: \(p.terminationStatus)") }
        try p.run()
        process = p
        note("engine started, pid \(p.processIdentifier)")
    }

    /// Ctrl-C, as in a terminal; killed if it hasn't gone after 6 s.
    func stop() {
        guard let p = process, p.isRunning else { return }
        p.interrupt()
        let deadline = Date().addingTimeInterval(6)
        while p.isRunning && Date() < deadline { usleep(50_000) }
        if p.isRunning { p.terminate() }
    }

    /// Calls `ready` on the main thread once the engine answers.
    func whenReady(_ ready: @escaping () -> Void) {
        let url = URL(string: "http://127.0.0.1:\(port)/api/system")!
        func poll() {
            URLSession.shared.dataTask(with: url) { _, response, _ in
                if (response as? HTTPURLResponse)?.statusCode == 200 {
                    DispatchQueue.main.async(execute: ready)
                } else {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.1, execute: poll)
                }
            }.resume()
        }
        poll()
    }
}

/// Whether a child of the app (the bundle's Python, as the engine is) can read `url` where it is (question 11).
func childCanRead(_ url: URL) -> String {
    let p = Process()
    p.executableURL = python
    p.arguments = ["-c", "import sys; f = open(sys.argv[1], 'rb'); print(len(f.read(1 << 20)), 'bytes read')", url.path]
    p.environment = engineEnvironment()
    let pipe = Pipe()
    p.standardOutput = pipe
    p.standardError = pipe
    do { try p.run() } catch { return "couldn't start Python: \(error)" }
    p.waitUntilExit()
    let said = String(data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
    let lastLine = said.split(separator: "\n").last.map(String.init) ?? ""
    return (p.terminationStatus == 0 ? "yes: " : "no: ") + lastLine
}

func tellReadable(_ urls: [URL], how: String) {
    let kept = UserDefaults.standard.stringArray(forKey: "SpikeFiles") ?? []
    UserDefaults.standard.set(Array(Set(kept + urls.map(\.path))), forKey: "SpikeFiles")
    let lines = urls.map { url -> String in
        let shell = FileManager.default.isReadableFile(atPath: url.path) ? "yes" : "no"
        let line = "\(how) \(url.path)\n  the shell can read it: \(shell)\n  the engine's Python can read it: \(childCanRead(url))"
        note(line)
        return line
    }
    let alert = NSAlert()
    alert.messageText = "Spike: question 11"
    alert.informativeText = lines.joined(separator: "\n\n")
    alert.runModal()
}

/// The web view: an audio file dropped on it is taken by the shell; anything else (a cover) goes to the page. The
/// page's title bar (its <header>) moves the window, as a Mac's does, except on its buttons and links: the page
/// says where those are (`titleBar`), so a press can be told apart at once, while it's still a press.
final class WebView: WKWebView {
    var titleBar: (height: CGFloat, holes: [NSRect]) = (0, [])

    override func mouseDown(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        let at = NSPoint(x: p.x, y: isFlipped ? p.y : bounds.height - p.y)      // from the top, as the page measures
        guard at.y < titleBar.height, !titleBar.holes.contains(where: { $0.contains(at) }), let window else {
            return super.mouseDown(with: event)
        }
        if event.clickCount == 2 {
            switch UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") {
            case "Minimize": window.performMiniaturize(nil)
            case "None": break
            default: window.performZoom(nil)
            }
        } else {
            window.performDrag(with: event)
        }
    }

    private func audio(_ info: NSDraggingInfo) -> [URL]? {
        let urls = info.draggingPasteboard.readObjects(forClasses: [NSURL.self],
                                                       options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        return !urls.isEmpty && urls.allSatisfy({ audioKinds.contains($0.pathExtension.lowercased()) }) ? urls : nil
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        audio(sender) != nil ? .copy : super.draggingEntered(sender)
    }

    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        audio(sender) != nil ? .copy : super.draggingUpdated(sender)
    }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        guard let urls = audio(sender) else { return super.performDragOperation(sender) }
        DispatchQueue.main.async { tellReadable(urls, how: "dropped:") }
        return true
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler,
                         UNUserNotificationCenterDelegate {
    let engine = Engine()
    // Question 10: updates, from the feed named in Info.plist (SUFeedURL), checked only when asked.
    let updater = SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: nil, userDriverDelegate: nil)
    var window: NSWindow!
    var web: WebView!
    var activity: NSObjectProtocol?
    var loadedOnce = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        note("--- launched, \(Bundle.main.bundlePath)")
        UNUserNotificationCenter.current().delegate = self
        makeMenus()
        makeWindow()
        // Question 6: a closed window mustn't let macOS slow the engine down mid-side. Off with
        // `defaults write app.leadertape SpikeNoActivity -bool YES`, to see what happens without it.
        if !UserDefaults.standard.bool(forKey: "SpikeNoActivity") {
            activity = ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .idleSystemSleepDisabled],
                                                             reason: "Leadertape may be recording")
        }
        note("activity held: \(activity != nil)")
        // Question 11, later: the files dropped or chosen before, read again with no drop this time.
        DispatchQueue.global().async {
            for path in UserDefaults.standard.stringArray(forKey: "SpikeFiles") ?? [] {
                note("read again at launch: \(path)\n  the engine's Python can read it: \(childCanRead(URL(fileURLWithPath: path)))")
            }
        }
        do {
            try engine.start()
        } catch {
            note("engine didn't start: \(error)")
            return
        }
        engine.whenReady { [self] in
            note("engine ready")
            web.load(URLRequest(url: URL(string: "http://127.0.0.1:\(port)/")!))
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        engine.stop()
        note("quit")
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        return true
    }

    // MARK: the window

    func makeWindow() {
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        let controller = config.userContentController
        controller.add(self, name: "leadertape")
        // The page knows it's in the app (host.ts), and tells the shell where its title bar is, and where in it
        // the things to click are, whenever they may have moved.
        controller.addUserScript(WKUserScript(source: """
            window.leadertapeHost = { send: (name, detail) => webkit.messageHandlers.leadertape.postMessage({ name, detail }) };
            (() => {
              let queued = false;
              const tell = () => {
                queued = false;
                const bar = document.querySelector("header");
                const height = bar ? bar.getBoundingClientRect().bottom : 0;
                const holes = bar ? [...bar.querySelectorAll("a, button, input, select, textarea, [role=button], [tabindex]:not([tabindex='-1'])")]
                  .map((el) => el.getBoundingClientRect()).filter((r) => r.width && r.height)
                  .map((r) => [r.x, r.y, r.width, r.height]) : [];
                webkit.messageHandlers.leadertape.postMessage({ name: "titleBar", detail: { height, holes } });
              };
              const soon = () => { if (!queued) { queued = true; requestAnimationFrame(tell); } };
              addEventListener("resize", soon);
              addEventListener("DOMContentLoaded", () => {
                new MutationObserver(soon).observe(document.body, { childList: true, subtree: true, attributes: true });
                soon();
              });
            })();
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = WebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        if #available(macOS 13.3, *) { web.isInspectable = true }

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1320, height: 840),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "Leadertape"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.toolbar = NSToolbar()              // an empty toolbar, so the title bar is 38px: the page's own
        window.toolbarStyle = .unifiedCompact
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 900, height: 600)
        window.contentView = web
        window.setFrameAutosaveName("Main")
        window.center()
        window.makeKeyAndOrderFront(nil)
        note("window shown")
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if !loadedOnce {
            loadedOnce = true
            note("page loaded")
            let bar = window.standardWindowButton(.closeButton)?.superview?.frame
            note("title bar: \(bar.map { "\(Int($0.height))px" } ?? "?") high")
        }
    }

    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let name = body["name"] as? String else { return }
        if name == "titleBar", let d = body["detail"] as? [String: Any] {
            let height = (d["height"] as? NSNumber).map { CGFloat($0.doubleValue) } ?? 0
            let holes = (d["holes"] as? [[NSNumber]] ?? []).filter { $0.count == 4 }.map {
                NSRect(x: $0[0].doubleValue, y: $0[1].doubleValue, width: $0[2].doubleValue, height: $0[3].doubleValue)
            }
            if web.titleBar.height != height { note("page's title bar: \(Int(height))px, \(holes.count) things to click") }
            web.titleBar = (height, holes)
        } else {
            note("page sent \(name)")
        }
    }

    // "Choose a file" in the page: the system's open panel.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.beginSheetModal(for: window) { result in
            completionHandler(result == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.runModal()
        completionHandler()
    }

    // MARK: menus

    func makeMenus() {
        let main = NSMenu()
        func menu(_ title: String, _ items: [NSMenuItem]) {
            let item = NSMenuItem()
            let m = NSMenu(title: title)
            items.forEach(m.addItem)
            item.submenu = m
            main.addItem(item)
        }
        func item(_ title: String, _ action: Selector, _ key: String = "", target: AnyObject? = nil) -> NSMenuItem {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
            i.target = target
            return i
        }
        menu("Leadertape", [
            item("Check for Updates…", #selector(SPUStandardUpdaterController.checkForUpdates(_:)), "", target: updater),
            .separator(),
            item("Hide Leadertape", #selector(NSApplication.hide(_:)), "h"),
            .separator(),
            item("Quit Leadertape", #selector(NSApplication.terminate(_:)), "q"),
        ])
        menu("File", [
            item("Open Recording…", #selector(openRecording), "o", target: self),
            item("Test Notification", #selector(testNotification), "", target: self),
            item("Show the Spike's Log", #selector(showLog), "", target: self),
            .separator(),
            item("Close Window", #selector(NSWindow.performClose(_:)), "w"),
        ])
        menu("Edit", [
            item("Undo", Selector(("undo:")), "z"),
            item("Redo", Selector(("redo:")), "Z"),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
        ])
        menu("Window", [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:))),
            item("Leadertape", #selector(showWindow), "", target: self),
        ])
        NSApp.mainMenu = main
    }

    @objc func showWindow() { window.makeKeyAndOrderFront(nil) }

    @objc func showLog() { NSWorkspace.shared.open(logs) }

    @objc func openRecording() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.beginSheetModal(for: window) { result in
            if result == .OK { tellReadable(panel.urls, how: "chosen:") }
        }
    }

    // macOS keeps an app's notifications to itself while it's in front, unless it says to show them.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        note("notification shown while in front")
        done([.banner, .list, .sound])
    }

    // Question 8: a notification from the app itself, ad-hoc signed.
    @objc func testNotification() {
        let center = UNUserNotificationCenter.current()
        center.requestAuthorization(options: [.alert, .sound]) { granted, error in
            note("notifications allowed: \(granted)\(error.map { ", \($0)" } ?? "")")
            guard granted else { return }
            let content = UNMutableNotificationContent()
            content.title = "Leadertape"
            content.body = "A notification from the spike."
            center.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)) { error in
                note("notification sent\(error.map { ": \($0)" } ?? "")")
            }
        }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
