// The Mac app's shell (docs/mac-app-plan.md): a window showing the page of an engine it starts itself, the bundle's
// own Python running `leadertape serve --app` (server/shell.py says what that engine does).
//
// For now, B1's: enough to make the app and check it (mac/build.sh, mac/check.sh). B2 makes it the real shell: the
// launch screen, an engine that won't start said in the window, the menus, the bridge's messages. It knows nothing
// about rips, and never will: it shows, starts, stops and relays.
//
// What it does is noted in ~/Library/Logs/Leadertape/shell.log, and the engine's own output (stderr) goes to
// engine.log beside it. LEADERTAPE_LOGS moves both.
//
// For mac/check.sh, from the environment it's started with:
// - LEADERTAPE_SHELL_INFO: a file the shell writes, as JSON, what's needed to talk to the engine: its port and
//   token, its pid and the shell's, the window's number, and whether the page has loaded.
// - LEADERTAPE_FAKE_INPUT: passed on to the engine as --fake-input (a recording played as if from an interface).
// - Everything else, LEADERTAPE_HOME and the rest included, is passed on to the engine as it is.

import AppKit
import WebKit

let launchedAt = Date()
let environment = ProcessInfo.processInfo.environment
let logs = environment["LEADERTAPE_LOGS"].map { URL(fileURLWithPath: $0) }
    ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/Leadertape")
let resources = Bundle.main.resourceURL!
let python = resources.appendingPathComponent("python/bin/python3")
let preferredPort = 8766          // the page keeps its theme and sidebar per address, so the same one each launch

/// A line in shell.log, with the seconds since launch.
func note(_ text: String) {
    try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
    let line = String(format: "%7.2f  %@\n", Date().timeIntervalSince(launchedAt), text)
    let file = logs.appendingPathComponent("shell.log")
    if let h = try? FileHandle(forWritingTo: file) {
        h.seekToEndOfFile()
        h.write(line.data(using: .utf8)!)
        try? h.close()
    } else {
        try? line.write(to: file, atomically: true, encoding: .utf8)
    }
}

/// Whether nothing is listening on 127.0.0.1:`port`, so the engine can have it.
func portIsFree(_ port: Int) -> Bool {
    let s = socket(AF_INET, SOCK_STREAM, 0)
    guard s >= 0 else { return false }
    defer { close(s) }
    var on: Int32 = 1          // as uvicorn binds: a port whose last connections are still closing (TIME_WAIT) is free
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &on, socklen_t(MemoryLayout<Int32>.size))
    var addr = sockaddr_in()
    addr.sin_family = sa_family_t(AF_INET)
    addr.sin_port = in_port_t(UInt16(port).bigEndian)
    addr.sin_addr.s_addr = inet_addr("127.0.0.1")
    return withUnsafePointer(to: &addr) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(s, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
    } == 0
}

/// A new token each launch, for the engine to accept the shell's calls (and the page's) by.
func newToken() -> String {
    var bytes = [UInt8](repeating: 0, count: 32)
    guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else {
        return (UUID().uuidString + UUID().uuidString).replacingOccurrences(of: "-", with: "")
    }
    return bytes.map { String(format: "%02x", $0) }.joined()
}

/// The engine: `python3 -m leadertape serve --app`, as a child of the app. It says it's ready, and sends
/// notifications, as JSON lines on its stdout; it stops when its stdin closes, which happens by itself if the app
/// crashes, so nothing is left running.
final class Engine {
    let token = newToken()
    private(set) var port: Int?
    private var process: Process?
    private var stdin: Pipe?
    private var pending = Data()
    var onReady: ((Int) -> Void)?

    var pid: Int32? { process?.processIdentifier }

    /// The engine's environment: the app's, with ffmpeg and ffprobe from the bundle first, and no Python settings
    /// from outside (a PYTHONPATH of the person's would reach into the bundle's Python).
    func environment() -> [String: String] {
        var env = ProcessInfo.processInfo.environment.filter { !$0.key.hasPrefix("PYTHON") }
        env["PATH"] = resources.appendingPathComponent("bin").path + ":/usr/bin:/bin:/usr/sbin:/sbin"
        env["PYTHONDONTWRITEBYTECODE"] = "1"      // nothing is written inside a signed bundle
        env["PYTHONNOUSERSITE"] = "1"
        env["LEADERTAPE_TOKEN"] = token
        env.removeValue(forKey: "LEADERTAPE_FAKE_INPUT")
        return env
    }

    func start() throws {
        try FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let logFile = logs.appendingPathComponent("engine.log")
        if !FileManager.default.fileExists(atPath: logFile.path) {
            FileManager.default.createFile(atPath: logFile.path, contents: nil)
        }
        let log = try FileHandle(forWritingTo: logFile)
        log.seekToEndOfFile()

        var args = ["-m", "leadertape", "serve", "--app", "--port", String(portIsFree(preferredPort) ? preferredPort : 0)]
        if let fake = ProcessInfo.processInfo.environment["LEADERTAPE_FAKE_INPUT"], !fake.isEmpty {
            args += ["--fake-input", fake]
        }
        let p = Process()
        p.executableURL = python
        p.arguments = args
        p.environment = environment()
        let input = Pipe(), output = Pipe()
        p.standardInput = input
        p.standardOutput = output
        p.standardError = log
        output.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            if data.isEmpty { h.readabilityHandler = nil } else { self?.received(data) }
        }
        p.terminationHandler = { p in note("engine exited: \(p.terminationStatus)") }
        try p.run()
        process = p
        stdin = input
        note("engine started, pid \(p.processIdentifier): \(args.joined(separator: " "))")
    }

    private func received(_ data: Data) {
        pending.append(data)
        while let nl = pending.firstIndex(of: 0x0A) {
            let line = pending[pending.startIndex..<nl]
            pending.removeSubrange(pending.startIndex...nl)
            guard let obj = try? JSONSerialization.jsonObject(with: line) as? [String: Any], let t = obj["t"] as? String
            else {
                note("engine said something that isn't a line for the shell: \(String(decoding: line, as: UTF8.self))")
                continue
            }
            switch t {
            case "ready":
                guard let port = (obj["port"] as? NSNumber)?.intValue else { continue }
                note("engine ready on port \(port), version \(obj["version"] ?? "?")")
                DispatchQueue.main.async { self.port = port; self.onReady?(port) }
            case "notify":      // B4 shows them; for now they're noted
                note("notification (\(obj["kind"] ?? "?")): \(obj["text"] ?? "")")
            default:
                note("engine sent \(t)")
            }
        }
    }

    /// Stops the engine as it asks to be: its stdin closed. It gives itself a few seconds to finish (a recording is
    /// kept); after 8 it's ended, and after 10 killed.
    func stop() {
        guard let p = process, p.isRunning else { return }
        try? stdin?.fileHandleForWriting.close()
        let deadline = Date().addingTimeInterval(8)
        while p.isRunning && Date() < deadline { usleep(50_000) }
        if p.isRunning {
            note("engine didn't stop within 8 s: ended")
            p.terminate()
            usleep(2_000_000)
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
        }
    }
}

/// The web view. The page's title bar (its <header>) moves the window, as a Mac's does, except on its buttons and
/// links: the script the shell puts in the page says where those are (`titleBar`), so a press can be told apart at
/// once, while it's still a press (B0's fifth answer).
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
}

/// What the shell puts in the page before it loads: `window.leadertapeHost`, so the page knows it's in the app
/// (web/src/host.ts), with `post` for its messages; and the title bar's place, sent whenever it may have moved.
let pageScript = """
    window.leadertapeHost = { post: (message) => webkit.messageHandlers.leadertape.postMessage(message) };
    (() => {
      let queued = false;
      const tell = () => {
        queued = false;
        const bar = document.querySelector("header");
        const height = bar ? bar.getBoundingClientRect().bottom : 0;
        const holes = bar ? [...bar.querySelectorAll("a, button, input, select, textarea, [role=button], [tabindex]:not([tabindex='-1'])")]
          .map((el) => el.getBoundingClientRect()).filter((r) => r.width && r.height)
          .map((r) => [r.x, r.y, r.width, r.height]) : [];
        webkit.messageHandlers.leadertape.postMessage({ name: "titleBar", args: [height, holes] });
      };
      const soon = () => { if (!queued) { queued = true; requestAnimationFrame(tell); } };
      addEventListener("resize", soon);
      addEventListener("DOMContentLoaded", () => {
        new MutationObserver(soon).observe(document.body, { childList: true, subtree: true, attributes: true });
        soon();
      });
    })();
    """

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    let engine = Engine()
    var window: NSWindow!
    var web: WebView!
    var loaded = false
    var sigterm: DispatchSourceSignal?

    func applicationDidFinishLaunching(_ notification: Notification) {
        note("--- launched, \(Bundle.main.bundlePath)")
        // SIGTERM (mac/check.sh, or the system) quits as Quit does, so the engine is stopped properly.
        signal(SIGTERM, SIG_IGN)
        sigterm = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        sigterm?.setEventHandler { note("SIGTERM"); NSApp.terminate(nil) }
        sigterm?.resume()
        makeMenus()
        makeWindow()
        engine.onReady = { [self] port in
            writeInfo()
            web.load(URLRequest(url: URL(string: "http://127.0.0.1:\(port)/")!))
        }
        do {
            try engine.start()
        } catch {
            note("engine didn't start: \(error)")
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

    /// LEADERTAPE_SHELL_INFO, for mac/check.sh: readable by this user only, as it holds the token.
    func writeInfo() {
        guard let path = ProcessInfo.processInfo.environment["LEADERTAPE_SHELL_INFO"], let port = engine.port else { return }
        let info: [String: Any] = ["port": port, "token": engine.token, "engine_pid": engine.pid ?? 0,
                                   "shell_pid": ProcessInfo.processInfo.processIdentifier,
                                   "window": window.windowNumber, "loaded": loaded]
        guard let data = try? JSONSerialization.data(withJSONObject: info) else { return }
        FileManager.default.createFile(atPath: path, contents: data, attributes: [.posixPermissions: 0o600])
    }

    // MARK: the window

    func makeWindow() {
        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        // Tab goes to every button and link, as in Chrome, not only to fields as in Safari (A1).
        config.preferences.tabFocusesLinks = true
        config.userContentController.add(self, name: "leadertape")
        config.userContentController.addUserScript(WKUserScript(source: pageScript, injectionTime: .atDocumentStart,
                                                                forMainFrameOnly: true))
        web = WebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        #if DEBUG
        if #available(macOS 13.3, *) { web.isInspectable = true }
        #endif

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1320, height: 840),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                          backing: .buffered, defer: false)
        window.title = "Leadertape"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.toolbar = NSToolbar()              // an empty toolbar, so the title bar is 38px: the page's own
        window.toolbarStyle = .unifiedCompact
        window.isReleasedWhenClosed = false
        window.minSize = NSSize(width: 1100, height: 700)
        window.contentView = web
        window.setFrameAutosaveName("Main")
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if !loaded {
            loaded = true
            note("page loaded")
            writeInfo()
        }
    }

    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let name = body["name"] as? String else { return }
        let args = body["args"] as? [Any] ?? []
        if name == "titleBar", args.count == 2 {
            let height = (args[0] as? NSNumber).map { CGFloat($0.doubleValue) } ?? 0
            let holes = (args[1] as? [[NSNumber]] ?? []).filter { $0.count == 4 }.map {
                NSRect(x: $0[0].doubleValue, y: $0[1].doubleValue, width: $0[2].doubleValue, height: $0[3].doubleValue)
            }
            web.titleBar = (height, holes)
        } else {
            note("page sent \(name)")         // the bridge's messages (A5) are B2's
        }
    }

    // "Choose a file" and "Choose a cover image" in the page: the Mac's open panel (B0's fourth answer).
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

    // MARK: menus (B2 makes the real ones)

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
            item("Hide Leadertape", #selector(NSApplication.hide(_:)), "h"),
            .separator(),
            item("Quit Leadertape", #selector(NSApplication.terminate(_:)), "q"),
        ])
        menu("File", [item("Close Window", #selector(NSWindow.performClose(_:)), "w")])
        // Without these, ⌘C and ⌘V do nothing in a web view.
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
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
