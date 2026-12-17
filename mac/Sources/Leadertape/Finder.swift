// Files from the Finder, the Dock and the window (docs/mac-app.md, “Files from the Finder, the Dock and the window”),
// and showing files in the Finder.
//
// - A recording opened with Leadertape from the Finder ("Open With", or a double-click where Leadertape is that kind
//   of file's app), dropped on its Dock icon, or chosen with File › Open Recording… becomes a rip of the file where
//   it is: nothing is copied. The shell hands its path to the engine (`POST /api/inbox/local`), with its own
//   token, and sends the page to the rip. A file that's a rip already goes to that rip (`open_its_rip`), as a document
//   opened again goes to its window. What the engine refuses (a file it can't read, say) is said in its words, on the
//   window, with “Open System Settings” when macOS doesn't let Leadertape use the file's folder. Opened before
//   the page is there (Leadertape started by opening a file), it waits for the page.
//   Info.plist says what Leadertape opens: WAV, AIFF, FLAC and MP3, as an alternate (`LSHandlerRank`), so those files
//   stay with whatever opens them now (the Music app, say).
// - A recording dropped on the window: the page shows where it can be dropped and takes the drop, as in a browser
//   (on New rip, with its release info), but a drop gives the page the file's bytes, not its path. So the web view
//   keeps the paths of each drop as it lets it through to the page (WebView.swift), and the page asks for them
//   (`dropped`, web/src/host.ts) to rip the recording where it is. Anything else dropped (a cover image, a .txt for
//   the release info) is the page's, as ever.
// - Show in Finder: what the engine asks the shell to show (`{"t": "reveal", "paths"}`: File › Show in Finder, the
//   paths on the success screen, and the folder on a made rip's review, which selects several), and the engine's log
//   ("Show the log"), shown in the Finder with the files selected. The paths are the engine's; the shell only shows them.
//
// For mac/check.sh (a launch with LEADERTAPE_SHELL_INFO), what's written into the info file (`finder`): each file
// opened (its path, and the rip it went to or the engine's refusal), the Dock's bar (Dock.swift), what the page was
// told was dropped, and what would have been shown in the Finder: a check never opens a Finder window, and never
// shows a refusal. And SIGUSR2's `<info file>.do` (Switches.swift) can carry, besides its `eval`:
// - `"open": [path, …]`: opened as if from the Finder or the Dock (`application(_:open:)`), without LaunchServices;
// - `"drop": [path, …]`: kept as if just dropped on the window, for the page to ask for;
// - `"menu": "Show in Finder"`: that item of the menus chosen if it can be now; whether it could is `finder.menu`.

import AppKit

final class Opening {
    /// Files opened, waiting for the page to be shown (and for the engine to be ready, which comes first).
    var waiting: [URL] = []
    var working = false
    /// Each file opened, and what came of it, for mac/check.sh.
    var opened: [[String: Any]] = []
    /// What was shown in the Finder, or would have been, in a check.
    var revealed: [String] = []
    /// How many times the page asked where its drop came from, and the last answer.
    var dropsAsked: [[String]] = []
    /// mac/check.sh's last `menu`.
    var menu: [String: Any]?
    let dock = DockProgress()
}

let opening = Opening()

extension AppDelegate {
    /// Called once at launch.
    func followFinderAndDock() {
        engine.onProgress = { progress in opening.dock.engine(progress) }
        engine.onReveal = { [weak self] paths in self?.showInFinder(paths.map { URL(fileURLWithPath: $0) }) }
        opening.dock.changed = { [weak self] in self?.writeInfo() }
        opening.dock.start()
    }

    // MARK: files opened from the Finder, the Dock, File › Open Recording…

    /// From the Finder ("Open With", a double-click) and the Dock (a file dropped on the icon), before the app has
    /// finished launching too.
    func application(_ application: NSApplication, open urls: [URL]) {
        let files = urls.filter { $0.isFileURL && FileManager.default.fileExists(atPath: $0.path) }
        for url in urls where !files.contains(url) { note("opened, but not a file there: \(url.absoluteString)") }
        if otherCopy != nil { return handingOver += files }    // for the Leadertape already running (OneCopy.swift)
        rip(files)
    }

    /// File › Open Recording…: the Mac's file panel, for one or more.
    @objc func openRecording(_ sender: Any?) {
        guard !panelOpen else { return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = true
        panel.allowedContentTypes = recordingTypes
        panel.message = "Choose a recording to rip."
        panel.prompt = "Open"
        bringForward()
        panelOpen = true
        panel.beginSheetModal(for: window) { [self] result in
            panelOpen = false
            if result == .OK { rip(panel.urls) }
        }
    }

    /// Each a rip of the file where it is, once the page is there.
    func rip(_ files: [URL]) {
        guard !files.isEmpty else { return }
        note("to rip where they are: \(files.map(\.path).joined(separator: ", "))")
        opening.waiting += files
        if window != nil { bringForward() }      // (nil: launched by opening a file, and the window is still to come)
        ripWaiting()
    }

    /// The files waiting, one at a time, if the page is there: then the page goes to the last rip, and anything
    /// refused is said.
    func ripWaiting() {
        guard screen == "page", let port = engine.port, !opening.working, !opening.waiting.isEmpty else { return }
        let files = opening.waiting
        opening.waiting = []
        opening.working = true
        var rips: [String] = [], refused: [String] = [], notAllowed = false
        func next(_ i: Int) {
            guard i < files.count else {
                opening.working = false
                if let last = rips.last { send("navigate", ["hash": "#/rip/\(last)"]) }
                if !refused.isEmpty { say(refused, notAllowed: notAllowed) }
                writeInfo()
                return ripWaiting()                 // any opened meanwhile
            }
            ripWhereItIs(files[i], port: port) { rip, why, folderRefused in
                var done: [String: Any] = ["path": files[i].path]
                if let rip {
                    rips.append(rip)
                    done["rip"] = rip
                    note("a rip of \(files[i].path): \(rip)")
                } else {
                    refused.append(why)
                    notAllowed = notAllowed || folderRefused
                    done["refused"] = why
                    note("not a rip, \(files[i].path): \(why)")
                }
                opening.opened.append(done)
                next(i + 1)
            }
        }
        next(0)
    }

    /// `POST /api/inbox/local`: the rip's id, or why not (the engine's words, when it said) and whether it's because
    /// macOS doesn't let Leadertape use the file's folder (the engine's `refused`).
    func ripWhereItIs(_ file: URL, port: Int, then: @escaping (String?, String, Bool) -> Void) {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/api/inbox/local")!, timeoutInterval: 60)
        request.httpMethod = "POST"
        request.setValue(engine.token, forHTTPHeaderField: "X-Leadertape-Token")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["path": file.path, "open_its_rip": true])
        URLSession.shared.dataTask(with: request) { data, response, error in
            let answer = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            let ok = (response as? HTTPURLResponse)?.statusCode == 200
            let rip = ok ? (answer?["id"] as? String).flatMap { id in
                id.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }) ? id : nil
            } : nil
            let why = answer?["detail"] as? String
                ?? "“\(file.lastPathComponent)” couldn't be opened: \(error?.localizedDescription ?? "Leadertape's engine didn't say why.")"
            let folderRefused = (answer?["refused"] as? NSNumber)?.boolValue ?? false
            DispatchQueue.main.async { then(rip, why, folderRefused) }
        }.resume()
    }

    /// What the engine refused, in its words, on the window; with "Open System Settings" (as the page has it)
    /// when it's a folder macOS doesn't let Leadertape use. A check shows nothing: it's in the info file.
    func say(_ refused: [String], notAllowed: Bool) {
        guard !keepsNothing else { return note("not said (a check): \(refused.joined(separator: " "))") }
        let alert = NSAlert()
        alert.messageText = refused[0]
        alert.informativeText = refused.dropFirst().joined(separator: "\n")
        alert.addButton(withTitle: "OK")
        if notAllowed { alert.addButton(withTitle: "Open System Settings") }
        let answered = { [self] (response: NSApplication.ModalResponse) in
            guard response == .alertSecondButtonReturn else { return }
            openSystemSettings("files_and_folders")
        }
        if window.attachedSheet == nil { alert.beginSheetModal(for: window, completionHandler: answered) } else { answered(alert.runModal()) }
    }

    /// The window to the front, as for a notification clicked: out of the Dock, or open again if it was closed.
    func bringForward() {
        if window.isMiniaturized { window.deminiaturize(nil) }
        if unseen {
            window.orderFront(nil)          // mac/check.sh's: on the screen, still unseen, taking no focus
        } else {
            NSApp.activate(ignoringOtherApps: true)
            window.makeKeyAndOrderFront(nil)
        }
    }

    // MARK: the window's drop

    /// The page's `dropped`: the paths of the files just dropped on the window (in the last minute), once.
    func answerDropped(_ id: Int?) {
        let (at, files) = web.dropped
        web.dropped = (.distantPast, [])
        let paths = Date().timeIntervalSince(at) < 60 ? files.map(\.path) : []
        opening.dropsAsked.append(paths)
        note("the page asked where its drop came from: \(paths.isEmpty ? "nowhere known" : paths.joined(separator: ", "))")
        answer(id, paths.isEmpty ? nil : paths)
        writeInfo()
    }

    // MARK: Show in Finder

    /// Files shown in the Finder, selected together; in a check, only noted.
    func showInFinder(_ files: [URL]) {
        opening.revealed += files.map(\.path)
        writeInfo()
        let paths = files.map(\.path).joined(separator: ", ")
        guard !keepsNothing else { return note("not shown in the Finder (a check): \(paths)") }
        NSWorkspace.shared.activateFileViewerSelecting(files)
    }

    // MARK: for mac/check.sh

    /// What goes into the info file.
    func finderInfo() -> [String: Any] {
        ["opened": opening.opened, "dock": opening.dock.info, "dropped": opening.dropsAsked,
         "revealed": opening.revealed, "menu": opening.menu ?? NSNull()]
    }

    #if CHECK_HOOKS
    /// The `.do` file's `open`, `drop` and `menu` (see the top of this file). `n` is the `.do`'s. Only in a build for
    /// checks (main.swift).
    func finderForCheck(_ what: [String: Any], n: Int) {
        if let paths = what["drop"] as? [String] {
            web.dropped = (Date(), paths.map { URL(fileURLWithPath: $0) })
        }
        if let paths = what["open"] as? [String] {
            application(NSApp, open: paths.map { URL(fileURLWithPath: $0) })
        }
        if let title = what["menu"] as? String {
            let items = (NSApp.mainMenu?.items ?? []).compactMap(\.submenu).flatMap(\.items)
            let item = items.first { $0.title == title }
            let can = item.map { validateMenuItem($0) } ?? false
            if let item, can, let action = item.action { NSApp.sendAction(action, to: item.target, from: item) }
            opening.menu = ["n": n, "title": title, "chosen": can]
        }
    }
    #endif
}
