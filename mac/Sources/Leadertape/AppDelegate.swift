// The app: one window, showing the launch screen until the page has drawn, then the page; or, when the engine
// didn't start or stopped, the screen that says so.

import AppKit
import AVFoundation
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuItemValidation {
    let engine = Engine()
    var window: NSWindow!
    var web: WebView!
    /// Over the web view while it isn't showing the page: the launch screen, or the engine's failure.
    var cover: NSView?
    var sigterm: DispatchSourceSignal?

    /// What the window shows: `launch`, `page`, `failed` (the engine didn't start) or `stopped` (it stopped
    /// after); and each in turn since launch, for mac/check.sh.
    var screen = "launch" { didSet { if screen != oldValue { screens.append(screen) }; writeInfo() } }
    var screens = ["launch"]
    var launchFont = ""                       // the font of the name on the launch screen, for mac/check.sh
    var failure: String?
    var loaded = false
    var microphoneAnswered = false
    var microphone = "not asked"
    /// What the page was last told about the microphone (`microphoneNow`).
    var microphoneTold: String?
    /// The refusal forgotten by "Ask for permission again", where macOS still says refused until Leadertape opens again.
    var microphoneForgotten = false
    /// "Open Leadertape again": opened again once this copy has quit.
    var openAgainAfterQuit = false
    var pageAsked = false
    var fullScreen = false
    var loadTries = 0
    /// What the page has said (`Bridge.swift`).
    var theme = "system"
    var menuState: [String: Bool] = [:]
    var panelOpen = false
    lazy var notices = Notices(app: self)     // Notifications.swift
    lazy var menuBar = MenuBar(app: self)     // MenuBar.swift
    lazy var updates = Updates(app: self)     // Updates.swift

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let otherCopy { return handOver(to: otherCopy) }     // (OneCopy.swift)
        note("--- launched, \(Bundle.main.bundlePath), \(appVersion)")
        // SIGTERM (mac/check.sh, or the system) quits as Quit does, so the engine is stopped properly: asking first
        // if something's running (Quitting.swift). From the run loop, not this handler, so the main queue isn't held
        // up while the question waits.
        signal(SIGTERM, SIG_IGN)
        sigterm = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        sigterm?.setEventHandler { note("SIGTERM"); RunLoop.main.perform { NSApp.terminate(nil) } }
        sigterm?.resume()

        NSWindow.allowsAutomaticWindowTabbing = false       // one window, so no tabs
        makeMenus()
        makeWindow()
        engine.onReady = { [weak self] _ in self?.loadPage() }
        engine.onFailed = { [weak self] wasReady, why in self?.engineFailed(wasReady: wasReady, why: why) }
        followTheEngine()                                   // (Quitting.swift)
        engine.onNotify = { [weak self] line in self?.notices.show(line) }
        notices.start()
        followSwitches()                                    // (Switches.swift)
        menuBar.start()
        followFinderAndDock()                               // (Finder.swift)
        writeInfo()
        // Somewhere it can't be updated (the disk image, a hidden copy of Downloads), asked first to be moved into
        // Applications (Applications.swift); then the microphone's question, and the engine.
        askToBeMoved { [self] in
            askForMicrophone()
            engine.start()
            updates.start()
            writeInfo()
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        engine.stop()
        note("quit")
        if openAgainAfterQuit { openAgainOnceGone() }
    }

    /// The page's "Open Leadertape again" (`reopen`): quit as ever, asking first if something's running, then open
    /// again, for macOS's question about the microphone. Kept on, the quit question cancels it (Quitting.swift).
    func openAgain() {
        note("open again: quitting first")
        openAgainAfterQuit = true
        NSApp.terminate(nil)
    }

    /// This copy opened again once it's gone: a shell that waits for this process to end, then opens the app (a copy
    /// opened while this one runs would only hand over to it: OneCopy.swift).
    func openAgainOnceGone() {
        let wait = Process()
        wait.executableURL = URL(fileURLWithPath: "/bin/sh")
        wait.arguments = ["-c", "while /bin/kill -0 \"$1\" 2>/dev/null; do /bin/sleep 0.2; done; exec /usr/bin/open \"$2\"",
                          "sh", String(ProcessInfo.processInfo.processIdentifier), Bundle.main.bundlePath]
        do {
            try wait.run()
            note("open again: once this copy's gone")
        } catch {
            note("open again: couldn't (\(error.localizedDescription))")
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        window?.makeKeyAndOrderFront(nil)          // (none, when handing over to another copy: OneCopy.swift)
        return true
    }

    // MARK: the microphone

    /// macOS asks once whether Leadertape may record, in its name; while that question is on screen, Record would fail
    /// (the interface doesn't start). So it's asked before the page is shown, and the page waits for the answer. Not on
    /// the pretend interface, which records from no microphone: so mac/check.sh never puts the question on screen.
    func askForMicrophone() {
        // Allowed in System Settings meanwhile, or refused there: the page is told when the app comes back to the front.
        for (name, object) in [(NSApplication.didBecomeActiveNotification, nil), (NSWindow.didBecomeKeyNotification, window)] {
            NotificationCenter.default.addObserver(forName: name, object: object, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.tellMicrophone() }
            }
        }
        let answered = { [weak self] (what: String) in
            guard let self else { return }
            self.microphone = what
            self.microphoneAnswered = true
            note("the microphone: \(what)")
            self.loadPage()
        }
        if fakeInput != nil { return answered("not asked (the pretend interface)") }
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: answered("allowed")
        case .denied: answered("refused")          // the recording will be silent: allowed again in System Settings
        case .restricted: answered("restricted")
        case .notDetermined:
            AVCaptureDevice.requestAccess(for: .audio) { ok in
                DispatchQueue.main.async { answered(ok ? "allowed, asked now" : "refused, asked now") }
            }
        @unknown default: answered("unknown")
        }
    }

    /// Whether macOS lets Leadertape record, as the page names it (`MicrophoneAllowed`, web/src/host.ts). On the pretend
    /// interface, allowed: nothing is recorded from a microphone there.
    func microphoneNow() -> String {
        if fakeInput != nil { return "allowed" }
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .denied: return microphoneForgotten ? "reopen" : "denied"
        case .restricted: return "restricted"
        case .notDetermined: return "unasked"
        default: return "allowed"
        }
    }

    /// The page told, if it's changed since it was last told (or asked).
    func tellMicrophone() {
        let now = microphoneNow()
        guard screen == "page", now != microphoneTold else { return }
        microphoneTold = now
        note("the microphone, told the page: \(now)")
        send("microphone", ["allowed": now])
        writeInfo()
    }

    /// The page's "Ask for permission again": refused once, macOS doesn't ask a second time, so the refusal is
    /// forgotten first (`tccutil reset Microphone`, for this app alone, which needs no administrator) and the question
    /// asked again.
    /// Where that can't be done, System Settings opens at Microphone instead. On macOS 14 the refusal is forgotten,
    /// but a running app is still told it's refused, and asking is refused at once, with no question (issue #52):
    /// then the page says macOS asks once Leadertape opens again (`reopen`), with a button that does that (`openAgain`).
    func askForMicrophoneAgain() {
        guard fakeInput == nil, AVCaptureDevice.authorizationStatus(for: .audio) == .denied else {
            note("the microphone isn't refused: not asked again")
            return tellMicrophone()
        }
        let app = Bundle.main.bundleIdentifier ?? "app.leadertape"
        DispatchQueue.global().async {
            let reset = Process()
            reset.executableURL = URL(fileURLWithPath: "/usr/bin/tccutil")
            reset.arguments = ["reset", "Microphone", app]
            let out = Pipe()
            reset.standardOutput = out
            reset.standardError = out
            var said: String
            var forgotten = false
            do {
                try reset.run()
                reset.waitUntilExit()
                said = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                said += " (\(reset.terminationStatus))"
                forgotten = reset.terminationStatus == 0
            } catch {
                said = error.localizedDescription
            }
            DispatchQueue.main.async { [self] in
                note("tccutil reset Microphone \(app): \(said)")
                guard AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined else {
                    if forgotten {
                        note("the microphone: forgotten, but still refused here: asked once Leadertape opens again")
                        microphoneForgotten = true
                        return tellMicrophone()
                    }
                    note("the microphone: System Settings opened instead")
                    openSystemSettings("microphone")
                    return
                }
                tellMicrophone()           // unasked, while macOS's question is on the screen
                AVCaptureDevice.requestAccess(for: .audio) { ok in
                    DispatchQueue.main.async { [self] in
                        note("the microphone, asked again: \(ok ? "allowed" : "refused")")
                        tellMicrophone()
                    }
                }
            }
        }
    }

    // MARK: the window

    func makeWindow() {
        let config = WKWebViewConfiguration()
        // A launch for a check keeps nothing of the page's (its theme, the sidebar) where the person's app keeps it.
        config.websiteDataStore = keepsNothing ? .nonPersistent() : .default()
        config.mediaTypesRequiringUserActionForPlayback = []           // sound may play without a click first
        config.preferences.tabFocusesLinks = true    // Tab goes to every button and link, as in Chrome
        config.userContentController.add(self, name: "leadertape")
        web = WebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.allowsBackForwardNavigationGestures = false
        web.allowsMagnification = false
        web.pageZoom = (Kept["PageZoom"] as? NSNumber).map { CGFloat($0.doubleValue) } ?? 1
        web.underPageBackgroundColor = Palette.paper
        #if DEBUG
        web.isInspectable = true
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
        window.tabbingMode = .disallowed
        window.isExcludedFromWindowsMenu = true    // the Window menu has its own item for it
        window.minSize = NSSize(width: 1100, height: 700)
        window.backgroundColor = Palette.paper
        window.delegate = self
        followTheme(Kept["Theme"] as? String ?? "system")      // as the page last had it, so nothing flashes
        let content = NSView()
        web.frame = content.bounds
        web.autoresizingMask = [.width, .height]
        content.addSubview(web)
        window.contentView = content
        let launch = LaunchScreen()
        launchFont = launch.title.font.fontName
        show(launch)
        if keepsNothing {
            window.center()
        } else {
            let placed = window.setFrameUsingName("Main")
            window.setFrameAutosaveName("Main")                // its size and place, remembered
            if !placed { window.center() }
        }
        if unseen {
            window.alphaValue = 0
            window.ignoresMouseEvents = true
            // If another window covers this one, WebKit pauses animation frames and the page stops polling for activity.
            window.level = .floating
            window.orderFront(nil)
        } else if NSApp.isHidden {
            window.orderFront(nil)      // launched hidden (`open -j`, a login item set to hide): it stays hidden, and
        } else {                        // the window shows when the app does, from the Dock or the menu bar
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    /// Something over the page (or nothing: the page).
    func show(_ view: NSView?) {
        cover?.removeFromSuperview()
        cover = view
        guard let view, let content = window.contentView else { return }
        view.frame = content.bounds
        view.autoresizingMask = [.width, .height]
        content.addSubview(view, positioned: .above, relativeTo: web)
    }

    /// The page has drawn: the launch screen hands over to it, and is taken away, unless something else has taken its
    /// place meanwhile (the engine's failure, or another launch screen).
    func uncover() {
        guard let launch = cover as? LaunchScreen else { return show(nil) }
        launch.handOff(zoom: web.pageZoom) { [weak self, weak launch] in
            guard let self, let launch, self.cover === launch else { return }
            self.show(nil)
            self.writeInfo()
        }
    }

    /// The window's own parts (its buttons, its background, the screens here) follow the page's theme.
    func followTheme(_ theme: String) {
        self.theme = theme
        window.appearance = theme == "light" ? NSAppearance(named: .aqua)
            : theme == "dark" ? NSAppearance(named: .darkAqua) : nil
    }

    /// Full screen: the empty toolbar that makes the title bar 38px is hidden with the menu bar, coming down with it,
    /// as macOS would otherwise show it on its own over the top of the page, an opaque bar covering the page's title
    /// bar (issue #43). (Not hidden by hand: shown again as full screen ends, it leaves the window's buttons too high.)
    func window(_ window: NSWindow, willUseFullScreenPresentationOptions proposed: NSApplication.PresentationOptions = [])
        -> NSApplication.PresentationOptions {
        proposed.union([.fullScreen, .autoHideMenuBar, .autoHideToolbar])
    }

    func windowWillEnterFullScreen(_ notification: Notification) {
        fullScreen = true
        send("window", ["fullscreen": true])
    }

    func windowWillExitFullScreen(_ notification: Notification) {
        fullScreen = false
        send("window", ["fullscreen": false])
    }

    // MARK: the page and the engine

    /// The engine's page, once the engine is ready and the microphone's question answered.
    func loadPage() {
        guard microphoneAnswered, let port = engine.port, !pageAsked else { return }
        pageAsked = true
        loaded = false
        loadTries = 0
        writeInfo()
        putPageScript()                     // the switches as they are now
        loadEngine(URLRequest(url: URL(string: "http://127.0.0.1:\(port)/")!))
    }

    /// One of the engine's pages, loaded in the window once its token is in the web view's cookies (`tokenCookie`):
    /// the engine refuses anything without it. Put there again before each load, in case WebKit has lost it (its
    /// network process ended, say).
    func loadEngine(_ request: URLRequest) {
        guard let cookie = tokenCookie(engine.token) else {
            note("the token's cookie couldn't be made: the page wasn't loaded")
            return
        }
        web.configuration.websiteDataStore.httpCookieStore.setCookie(cookie) { [self] in
            if pageAsked { web.load(request) }       // (not if the engine has stopped meanwhile)
        }
    }

    /// Whether `url` is the engine's own: only those stay in the window.
    func isEngine(_ url: URL?) -> Bool {
        guard let url, let port = engine.port else { return false }
        return url.scheme == "http" && url.host == "127.0.0.1" && url.port == port
    }

    func engineFailed(wasReady: Bool, why: String) {
        note("the engine failed: \(why)")
        pageAsked = false
        failure = why
        web.load(URLRequest(url: URL(string: "about:blank")!))         // the page stops asking an engine that's gone
        let text = wasReady
            ? "\(why) Anything that was being recorded is kept, up to where it stopped. “Try again” starts it again."
            : "\(why) “Show the log” shows the whole of its log in the Finder, to send with a report."
        show(FailureScreen(heading: wasReady ? "Leadertape stopped" : "Leadertape couldn't start", text: text,
                           log: engine.logTail(), target: self, tryAgain: #selector(tryAgain),
                           showLog: #selector(showLog)))
        screen = wasReady ? "stopped" : "failed"
        window.makeKeyAndOrderFront(nil)
    }

    @objc func tryAgain() {
        note("try again")
        failure = nil
        show(LaunchScreen())
        screen = "launch"
        engine.start()
    }

    @objc func showLog() {
        showInFinder([engineLog])                           // (Finder.swift)
    }

    /// LEADERTAPE_SHELL_INFO, for mac/check.sh: readable by this user only, as it holds the token.
    func writeInfo() {
        guard let infoFile else { return }
        let info: [String: Any] = [
            "port": engine.port ?? NSNull(), "token": engine.token, "engine_pid": engine.pid ?? NSNull(),
            "shell_pid": ProcessInfo.processInfo.processIdentifier, "window": window?.windowNumber ?? NSNull(),
            "loaded": loaded, "screen": screen, "screens": screens, "failure": failure ?? NSNull(),
            "covered": cover != nil, "launch_font": launchFont,
            "microphone": microphone, "theme": theme, "title_bar": web.map { $0.titleBar.height } ?? NSNull(),
            "title_bar_holes": web.map { $0.titleBar.holes.map { [$0.minX, $0.minY, $0.width, $0.height] } } ?? [],
            "microphone_told": microphoneTold ?? NSNull(),
            "window_open": window?.isVisible ?? false, "awake": awake.reason ?? NSNull(), "asked": quitting.asked,
            "notified": notices.notified, "held": notices.held, "clicked": notices.clicked ?? NSNull(),
            "switches": switchesInfo(), "menu_bar": menuBar.info(), "finder": finderInfo(), "placement": placementAsk.info,
            "settings_opened": settingsOpened,
            "version": appVersion, "build": appBuild, "updates": updates.info(),
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: info) else { return }
        FileManager.default.createFile(atPath: infoFile, contents: data, attributes: [.posixPermissions: 0o600])
    }
}

// MARK: - what the web view asks

extension AppDelegate: WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    /// Only the engine's own address stays in the window. A link elsewhere (Discogs, Bandcamp) opens in the default
    /// browser; a link that downloads (the report as Markdown) asks where to save it.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        if action.shouldPerformDownload { return decisionHandler(.download) }
        if isEngine(url) || ["about", "blob", "data"].contains(url?.scheme ?? "") { return decisionHandler(.allow) }
        if let url, action.targetFrame?.isMainFrame ?? true { openOutside(url) }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        let attachment = ((response.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") ?? "")
            .lowercased().hasPrefix("attachment")
        decisionHandler(attachment || !response.canShowMIMEType ? .download : .allow)
    }

    /// A link that would open a new window: the engine's own in this one, anything else in the browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url {
            if isEngine(url) { loadEngine(action.request) } else { openOutside(url) }
        }
        return nil
    }

    func openOutside(_ url: URL) {
        guard ["http", "https", "mailto"].contains(url.scheme?.lowercased() ?? "") else {
            return note("not opened: \(url.absoluteString)")
        }
        NSWorkspace.shared.open(url)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard isEngine(webView.url), !loaded else { return }
        loaded = true
        note("page loaded")
        writeInfo()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        note("the page didn't load: \(error.localizedDescription)")
        // The engine has said it's ready, so it's there: try again, a few times.
        guard pageAsked, let port = engine.port, loadTries < 5 else { return }
        loadTries += 1
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [self] in
            if pageAsked, engine.port == port { loadEngine(URLRequest(url: URL(string: "http://127.0.0.1:\(port)/")!)) }
        }
    }

    /// The web view's own process ended (it can, under memory pressure): the page again, behind the launch screen.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        note("the web view's process ended")
        guard engine.port != nil, screen == "page" || screen == "launch" else { return }
        show(LaunchScreen())
        screen = "launch"
        pageAsked = false
        loadPage()
    }

    // "Choose a cover image" in the page: the Mac's open panel. A recording is chosen with
    // `chooseFile` instead (Bridge.swift), so it's used where it is.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.beginSheetModal(for: window) { result in completionHandler(result == .OK ? panel.urls : nil) }
    }

    // `alert`, `confirm` and `prompt`, answered natively: the page uses none today, but one that does mustn't hang.
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = prompt
        let field = NSTextField(string: defaultText ?? "")
        field.frame = NSRect(x: 0, y: 0, width: 280, height: 22)
        alert.accessoryView = field
        alert.addButton(withTitle: "OK")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn ? field.stringValue : nil) }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    /// Where to save a download: asked, starting in Downloads.
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let url = panel.url else { return completionHandler(nil) }
            try? FileManager.default.removeItem(at: url)      // the panel has asked whether to replace it
            completionHandler(url)
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        note("a download failed: \(error.localizedDescription)")
    }
}
