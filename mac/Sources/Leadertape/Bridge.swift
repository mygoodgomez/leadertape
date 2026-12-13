// The shell's side of the bridge (docs/mac-app-plan.md, A5; the page's side is web/src/host.ts). The page posts
// `{name, args, id}` to `window.webkit.messageHandlers.leadertape`; the shell sends the page a `leadertape:host`
// event, `{name, …}`, for a menu command, and `{name: "answer", id, value}` for a message that's answered.

import AppKit
import UniformTypeIdentifiers
import UserNotifications
import WebKit

/// The recordings the file panel offers: those Leadertape rips (`ACCEPT` in web/src/Home.tsx, but for the tracklist).
let recordingTypes = ["wav", "aif", "aiff", "flac", "mp3"].compactMap { UTType(filenameExtension: $0) }

extension AppDelegate: WKScriptMessageHandler {
    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
        // Only from the engine's page, in this window.
        let origin = message.frameInfo.securityOrigin
        guard message.frameInfo.isMainFrame, origin.protocol == "http", origin.host == "127.0.0.1",
              origin.port == engine.port ?? -1,
              let body = message.body as? [String: Any], let name = body["name"] as? String else { return }
        let args = body["args"] as? [Any] ?? []
        let id = (body["id"] as? NSNumber)?.intValue
        switch name {
        case "ready":
            note("the page is ready")
            show(nil)
            screen = "page"
            if fullScreen { send("window", ["fullscreen": true]) }
        case "titleBar":
            guard let place = args.first as? [String: Any] else { return }
            let height = (place["height"] as? NSNumber).map { CGFloat($0.doubleValue) } ?? 0
            let holes = (place["holes"] as? [[NSNumber]] ?? []).filter { $0.count == 4 }.map {
                NSRect(x: $0[0].doubleValue, y: $0[1].doubleValue, width: $0[2].doubleValue, height: $0[3].doubleValue)
            }
            let first = web.titleBar.height == 0
            web.titleBar = (height, holes)
            if first { writeInfo() }
        case "themeChanged":
            guard let theme = args.first as? String, ["light", "dark", "system"].contains(theme) else { return }
            followTheme(theme)
            Kept["Theme"] = theme
            writeInfo()
        case "menus":
            for (key, on) in args.first as? [String: Any] ?? [:] { menuState[key] = (on as? NSNumber)?.boolValue ?? false }
        case "microphone":
            microphoneTold = microphoneNow()
            answer(id, microphoneTold)
            writeInfo()
        case "askForMicrophone":
            askForMicrophoneAgain()
        case "setAppSwitch":
            guard args.count == 2, let switchName = args[0] as? String, let on = (args[1] as? NSNumber)?.boolValue,
                  switchName.allSatisfy({ $0.isLetter || $0 == "_" }) else { return }
            setSwitch(switchName, on)
        case "chooseFolder":
            chooseFolder(at: args.first as? String, id: id)
        case "chooseFile":
            chooseFile(purpose: args.first as? String ?? "open", folder: args.count > 1 ? args[1] as? String : nil, id: id)
        case "notifications":
            UNUserNotificationCenter.current().getNotificationSettings { settings in
                let allowed: String
                switch settings.authorizationStatus {
                case .denied: allowed = "denied"
                case .notDetermined: allowed = "unasked"
                default: allowed = "allowed"           // authorized, provisional, ephemeral
                }
                DispatchQueue.main.async { self.answer(id, allowed) }
            }
        case "openNotificationSettings":
            let app = Bundle.main.bundleIdentifier ?? "app.leadertape"
            NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.Notifications-Settings.extension?id=\(app)")!)
        default:
            note("the page sent \(name), which the shell doesn't know")
            answer(id, nil)          // a page asking something new isn't left waiting
        }
    }

    /// A `leadertape:host` event for the page.
    func send(_ name: String, _ detail: [String: Any] = [:]) {
        guard screen == "page" || name == "answer" else { return }
        var detail = detail
        detail["name"] = name
        guard let json = try? JSONSerialization.data(withJSONObject: detail) else { return }
        web.evaluateJavaScript("dispatchEvent(new CustomEvent(\"leadertape:host\", {detail: \(String(decoding: json, as: UTF8.self))}))")
    }

    /// The answer to a message the page asked with `id`.
    func answer(_ id: Int?, _ value: Any?) {
        guard let id else { return }
        send("answer", ["id": id, "value": value ?? NSNull()])
    }

    // MARK: the app's switches

    /// The switches the page has set (open at login, the menu bar, Dock progress), as the page names them. Kept
    /// here; B7 makes them do what they say.
    func switches() -> [String: Bool] { Kept["Switches"] as? [String: Bool] ?? [:] }

    func setSwitch(_ name: String, _ on: Bool) {
        var all = switches()
        all[name] = on
        Kept["Switches"] = all
        note("switch \(name): \(on ? "on" : "off")")
    }

    // MARK: the Mac's panels

    /// The nearest folder there is to `path` (`~` meaning the home folder): the panel opens there.
    func folder(near path: String?) -> URL? {
        guard let path, !path.isEmpty else { return nil }
        var url = URL(fileURLWithPath: (path as NSString).expandingTildeInPath)
        var isFolder: ObjCBool = false
        while !(FileManager.default.fileExists(atPath: url.path, isDirectory: &isFolder) && isFolder.boolValue) {
            if url.path == "/" { return nil }
            url.deleteLastPathComponent()
        }
        return url
    }

    /// One panel at a time, as a sheet on the window; answered with the path chosen, or null.
    func runPanel(_ panel: NSOpenPanel, id: Int?) {
        guard !panelOpen else { return answer(id, nil) }
        panelOpen = true
        panel.beginSheetModal(for: window) { [self] result in
            panelOpen = false
            answer(id, result == .OK ? panel.url?.path : nil)
        }
    }

    func chooseFolder(at current: String?, id: Int?) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.prompt = "Choose"
        panel.directoryURL = folder(near: current)
        runPanel(panel, id: id)
    }

    /// A recording to rip where it is (`open`), or one that's moved, looked for from the folder it was in (`locate`).
    func chooseFile(purpose: String, folder start: String?, id: Int?) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowedContentTypes = recordingTypes
        panel.message = purpose == "locate" ? "Where is the recording now?" : "Choose a recording to rip."
        panel.prompt = "Choose"
        if let start { panel.directoryURL = folder(near: start) }
        runPanel(panel, id: id)
    }
}
