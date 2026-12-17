// The menu bar item (docs/mac-app.md, “The menu bar item”): while a record is being recorded, and "Show the recording
// in the menu bar" is on (Switches.swift), a dot and the time, `● 07:42`. Clicking it opens a menu: what's happening
// ("Playing", "Needle up", …), the levels as bars moving at the meters' rate, "Stop Recording" and "Open Leadertape".
// It works with the window closed: it never asks the page anything.
//
// The engine says when a recording starts and when it's saved (the `recording` of its `activity` lines, as followed
// by Quitting.swift). Meanwhile the item follows /api/record/events, the stream the page's Recording follows, and stops
// with /api/record/stop, the call the page's “Stop” makes: so the two can't disagree. The words are the engine's (the
// status line, `status_line`); the shell only formats the time and draws the levels, as the page's meters do. The
// stream is followed only while there's an item to show: it's let go when the recording's saved or the switch is
// switched off, so it never keeps a level check on New rip listening after the page has left it.
//
// A launch by mac/check.sh (LEADERTAPE_SHELL_INFO) writes what the item shows into the info file (`menu_bar`), and
// can have the shell press one of its menu's items (Switches.swift). Under LEADERTAPE_UNSEEN there is no item at all:
// the menu is made and followed as ever, and nothing is put in the menu bar.

import AppKit

/// What the item shows, from the lines of /api/record/events: what's happening, the time, the levels. Nothing but
/// the stream goes in, so it's tested on its own (mac/Tests).
struct TakeShown {
    /// Whether the take has been heard of yet: a snapshot or a status.
    private(set) var heard = false
    private(set) var phase: String?
    private(set) var seconds: Double = 0
    /// What's happening, in the engine's words.
    private(set) var statusLine: String?
    private(set) var channels = 2
    /// Each channel's loudest peak (dBFS) in the last of the meters, every tenth of a second.
    private(set) var levels: [Double] = []
    /// How many times the meters have come.
    private(set) var meters = 0
    /// The rip being recorded.
    private(set) var rip: String?

    /// The meters' scale, as the page's: from −60 dBFS to full scale.
    static let floor = -60.0

    mutating func take(_ event: String, _ data: [String: Any]) {
        switch event {
        case "snapshot", "status":
            heard = true
            phase = data["phase"] as? String
            seconds = (data["seconds"] as? NSNumber)?.doubleValue ?? seconds
            statusLine = data["status_line"] as? String
            channels = (data["channels"] as? NSNumber)?.intValue ?? channels
            rip = data["job"] as? String
            if event == "snapshot" || phase == "starting" { levels = [] }      // a new take, or one joined late
        case "messages":
            if data.keys.contains("status_line") { statusLine = data["status_line"] as? String }
        case "meter":
            guard let peaks = data["peaks"] as? [[NSNumber]], !peaks.isEmpty else { return }
            let count = peaks.map(\.count).max() ?? 0
            levels = (0..<count).map { ch in
                peaks.compactMap { ch < $0.count ? $0[ch].doubleValue : nil }.max() ?? -.infinity
            }
            meters += 1
        default:
            break
        }
    }

    /// In the menu bar: a dot and the time.
    var title: String { "● " + Self.clock(seconds) }

    /// “Stop Recording” does something only while it records, as the page's “Stop”.
    var canStop: Bool { phase == "recording" }

    /// The meters' names, as the page's: L and R, or M for one channel.
    var labels: [String] { channels == 1 ? ["M"] : ["L", "R"] }

    /// How far along its bar each meter is, 0 to 1. Empty bars once it isn't recording, as on the page.
    var bars: [Double] {
        labels.indices.map { ch in canStop && ch < levels.count ? Self.fraction(levels[ch]) : 0 }
    }

    /// The time as the page's Recording shows it: rounded to the second, "07:42", or "1:02:03" past an hour.
    static func clock(_ seconds: Double) -> String {
        let s = max(0, Int(seconds.rounded()))
        let h = s / 3600, m = s % 3600 / 60, ss = s % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, ss) : String(format: "%02d:%02d", m, ss)
    }

    static func fraction(_ db: Double) -> Double {
        db.isFinite ? min(1, max(0, (db - floor) / -floor)) : 0
    }
}

/// Server-sent events, as they come in pieces: each whole one, its name and its data (a JSON object).
struct EventStream {
    private var pending = Data()
    private var name = "message"
    private var data: [String] = []

    mutating func feed(_ chunk: Data) -> [(String, [String: Any])] {
        pending.append(chunk)
        var events: [(String, [String: Any])] = []
        while let nl = pending.firstIndex(of: 0x0A) {
            var line = String(decoding: pending[pending.startIndex..<nl], as: UTF8.self)
            pending.removeSubrange(pending.startIndex...nl)
            if line.hasSuffix("\r") { line.removeLast() }
            if line.isEmpty {                                                // the end of one
                if !data.isEmpty,
                   let obj = try? JSONSerialization.jsonObject(with: Data(data.joined(separator: "\n").utf8)),
                   let dict = obj as? [String: Any] {
                    events.append((name, dict))
                }
                name = "message"
                data = []
            } else if line.hasPrefix("event:") {
                name = line.dropFirst(6).trimmingCharacters(in: .whitespaces)
            } else if line.hasPrefix("data:") {
                var value = line.dropFirst(5)
                if value.first == " " { value = value.dropFirst() }
                data.append(String(value))
            }
        }
        return events
    }
}

/// The levels in the menu, as bars: the page's meters, smaller.
final class LevelsView: NSView {
    var labels: [String] = ["L", "R"] { didSet { if labels != oldValue { invalidateIntrinsicContentSize(); needsDisplay = true } } }
    var bars: [Double] = [] { didSet { if bars != oldValue { needsDisplay = true } } }

    private static let row: CGFloat = 9, gap: CGFloat = 5, inset: CGFloat = 6
    private static let target = (-16.0, -6.0)            // where the loudest parts should peak, as on the page

    init() {
        super.init(frame: NSRect(x: 0, y: 0, width: 220, height: 0))
        frame.size.height = height(for: 2)
    }

    required init?(coder: NSCoder) { fatalError() }

    private func height(for rows: Int) -> CGFloat {
        2 * Self.inset + CGFloat(rows) * Self.row + CGFloat(max(0, rows - 1)) * Self.gap
    }

    override var intrinsicContentSize: NSSize { NSSize(width: 220, height: height(for: labels.count)) }
    override var isFlipped: Bool { true }

    override func draw(_ dirtyRect: NSRect) {
        let font = NSFont.monospacedSystemFont(ofSize: NSFont.smallSystemFontSize - 2, weight: .regular)
        let left: CGFloat = 20, labelX: CGFloat = 20 - 13, right: CGFloat = 14
        let width = bounds.width - left - right
        for (i, label) in labels.enumerated() {
            let y = Self.inset + CGFloat(i) * (Self.row + Self.gap)
            let attrs: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: NSColor.secondaryLabelColor]
            let size = (label as NSString).size(withAttributes: attrs)
            (label as NSString).draw(at: NSPoint(x: labelX, y: y + (Self.row - size.height) / 2), withAttributes: attrs)
            let box = NSRect(x: left, y: y, width: width, height: Self.row)
            let lo = TakeShown.fraction(Self.target.0), hi = TakeShown.fraction(Self.target.1)
            Palette.accent.withAlphaComponent(0.22).setFill()
            NSRect(x: box.minX + width * lo, y: box.minY, width: width * (hi - lo), height: box.height).fill()
            NSColor.labelColor.setFill()
            let level = i < bars.count ? bars[i] : 0
            NSRect(x: box.minX, y: box.minY + 1, width: (width * level).rounded(), height: box.height - 2).fill()
            NSColor.labelColor.setStroke()
            let outline = NSBezierPath(rect: box.insetBy(dx: 0.5, dy: 0.5))
            outline.lineWidth = 1
            outline.stroke()
        }
    }
}

final class MenuBar: NSObject, URLSessionDataDelegate {
    private unowned let app: AppDelegate
    /// Whether the engine says a recording is being made.
    private var recording = false
    private var shown = TakeShown()
    private var item: NSStatusItem?
    let menu = NSMenu()
    private let line = NSMenuItem(title: "", action: nil, keyEquivalent: "")
    private let levels = LevelsView()
    private let stop = NSMenuItem(title: "Stop Recording", action: #selector(stopRecording), keyEquivalent: "")
    private let open = NSMenuItem(title: "Open Leadertape", action: #selector(openWindow), keyEquivalent: "")
    private lazy var session = URLSession(configuration: {
        let c = URLSessionConfiguration.ephemeral
        c.timeoutIntervalForRequest = 3600        // a stream: saving a long side can be a while without a word
        return c
    }(), delegate: self, delegateQueue: .main)
    private var stream: URLSessionDataTask?
    private var events = EventStream()
    private var written = Date.distantPast
    /// Whether the item is shown (or, unseen, would be).
    private var isShown = false
    /// For mac/check.sh: what “Stop Recording” was answered, each time.
    private var stopped: [String] = []

    init(app: AppDelegate) {
        self.app = app
        super.init()
        menu.autoenablesItems = false
        line.isEnabled = false
        let meters = NSMenuItem()
        meters.view = levels
        stop.target = self
        open.target = self
        [line, meters, .separator(), stop, open].forEach(menu.addItem)
    }

    /// Called once at launch: the engine's word on recording, and the switch.
    func start() {
        app.engine.onRecording = { [weak self] on in
            guard let self, on != self.recording else { return }
            self.recording = on
            self.follow()
            self.tellCheck()
        }
        appSwitches.observe(.menuBar) { [weak self] _ in self?.follow() }
    }

    /// Whether there's an item to show: the stream followed and the item shown, or both let go.
    private var wanted: Bool { recording && appSwitches[.menuBar] && app.engine.port != nil }

    private func follow() {
        if wanted {
            if stream == nil { listen() }
        } else {
            stream?.cancel()
            stream = nil
            events = EventStream()
            shown = TakeShown()
            hide()
        }
    }

    private func listen() {
        guard let port = app.engine.port else { return }
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/api/record/events")!)
        request.setValue(app.engine.token, forHTTPHeaderField: "X-Leadertape-Token")
        request.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        events = EventStream()
        stream = session.dataTask(with: request)
        stream?.resume()
        note("menu bar: following the recording")
    }

    // MARK: URLSessionDataDelegate (on the main queue)

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard dataTask === stream else { return }
        var news = false                  // anything but the meters, which come ten times a second
        for (name, fields) in events.feed(data) {
            shown.take(name, fields)
            news = news || name != "meter"
        }
        guard shown.heard else { return }
        show()
        if news || Date().timeIntervalSince(written) > 0.25 { tellCheck() }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        guard task === stream else { return }
        stream = nil
        guard wanted else { return }
        // The stream ended while still recording (the engine restarted, say): again in a second, if it's still wanted.
        note("menu bar: the stream ended (\(error?.localizedDescription ?? "by the engine")), following it again")
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [weak self] in
            guard let self, self.wanted, self.stream == nil else { return }
            self.listen()
        }
    }

    // MARK: the item and its menu

    private func show() {
        if item == nil && !unseen {
            item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
            item?.menu = menu
            note("menu bar: the item shown")
        } else if item == nil && !isShown {
            note("menu bar: the item would be shown (unseen, so not)")
        }
        isShown = true
        if let button = item?.button {
            // The menu bar's own font, with digits all the same width so the time doesn't jiggle; the dot in the
            // page's orange, as its REC light.
            let font = NSFont.monospacedDigitSystemFont(ofSize: NSFont.menuBarFont(ofSize: 0).pointSize, weight: .regular)
            let title = NSMutableAttributedString(string: shown.title,
                                                  attributes: [.font: font, .foregroundColor: NSColor.labelColor])
            title.addAttribute(.foregroundColor, value: Palette.accent, range: NSRange(location: 0, length: 1))
            if button.attributedTitle != title { button.attributedTitle = title }
        }
        line.title = shown.statusLine ?? ""
        line.isHidden = shown.statusLine == nil
        levels.labels = shown.labels
        levels.bars = shown.bars
        stop.isEnabled = shown.canStop
    }

    private func hide() {
        guard isShown else { return }
        menu.cancelTracking()
        if let item {
            NSStatusBar.system.removeStatusItem(item)
            note("menu bar: the item gone")
        } else {
            note("menu bar: the item would be gone (unseen)")
        }
        item = nil
        isShown = false
        levels.bars = []
        tellCheck()
    }

    /// The page's “Stop”: the same call.
    @objc func stopRecording() {
        guard let port = app.engine.port else { return }
        note("menu bar: Stop Recording")
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/api/record/stop")!, timeoutInterval: 20)
        request.httpMethod = "POST"
        request.setValue(app.engine.token, forHTTPHeaderField: "X-Leadertape-Token")
        URLSession.shared.dataTask(with: request) { [weak self] data, response, error in
            let status = (response as? HTTPURLResponse)?.statusCode
            let said = status == 200 ? "stopped"
                : "\(status.map(String.init) ?? error?.localizedDescription ?? "?"): \(String(decoding: data ?? Data(), as: UTF8.self))"
            DispatchQueue.main.async {
                note("menu bar: Stop Recording answered \(said)")
                self?.stopped.append(said)
                self?.tellCheck()
            }
        }.resume()
    }

    /// The window, brought forward at the rip being recorded.
    @objc func openWindow() {
        let window = app.window!
        if window.isMiniaturized { window.deminiaturize(nil) }
        if unseen {
            window.orderFront(nil)                 // mac/check.sh's: back on the screen, still unseen, taking no focus
        } else {
            NSApp.unhide(nil)
            NSApp.activate(ignoringOtherApps: true)
            window.makeKeyAndOrderFront(nil)
        }
        if let rip = shown.rip, rip.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }) {
            app.send("navigate", ["hash": "#/rip/\(rip)"])
        }
        tellCheck()
    }

    // MARK: for mac/check.sh

    private func tellCheck() {
        guard infoFile != nil else { return }
        written = Date()
        app.writeInfo()
    }

    /// What goes into the shell's info file.
    func info() -> [String: Any] {
        [
            "shown": isShown, "in_menu_bar": item != nil, "recording": recording,
            "title": isShown ? shown.title : NSNull(),
            "seconds": shown.seconds, "status_line": shown.statusLine ?? NSNull(),
            "levels": shown.levels.map { $0.isFinite ? ($0 * 10).rounded() / 10 : TakeShown.floor },
            "bars": levels.bars.map { ($0 * 1000).rounded() / 1000 }, "labels": shown.labels, "meters": shown.meters,
            "menu": menu.items.filter { !$0.isSeparatorItem && !$0.isHidden && $0.view == nil }
                .map { $0.action == nil || $0.isEnabled ? $0.title : "(\($0.title))" },     // (disabled)
            "stopped": stopped,
        ]
    }

    /// mac/check.sh has an item of the menu pressed, by its title: what's wrong, or "" once it's done.
    func press(_ title: String) -> String {
        guard isShown else { return "there's no menu bar item" }
        guard let i = menu.items.firstIndex(where: { $0.title == title }) else { return "no item “\(title)”" }
        guard menu.items[i].isEnabled else { return "“\(title)” is disabled" }
        note("menu bar: “\(title)” pressed, for mac/check.sh")
        menu.performActionForItem(at: i)
        return ""
    }
}
