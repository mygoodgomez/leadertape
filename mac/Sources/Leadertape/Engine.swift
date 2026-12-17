// The engine: `python3 -m leadertape serve --app`, as a child of the app (docs/mac-app.md, “The engine, started by the
// app”). It says it's ready, sends notifications and says what's running, as JSON lines on its stdout; it stops when
// its stdin closes, which happens by itself if the app crashes, so nothing is left running. Its stderr is its log,
// engine.log.

import Foundation

/// The page keeps its theme and sidebar per address (localStorage), so the engine is asked for the same port each
/// launch: 8766, or if something else has that, the first free one of the next few, so the address stays the same
/// from one launch to the next even then. Only with all of those taken is it any free port.
///
/// Each user account on the Mac runs a Leadertape of its own (issue vinylrip#140), so each starts at a port of its own in
/// those ten (`portsToTry`): the first account made (uid 501) at 8766, the next at 8767, and so on. Whether another
/// account's Leadertape is open then doesn't move this one's address. A port another account's engine has can't be
/// taken (macOS refuses a bind to a port another user is listening on), and the shell only ever talks to the port
/// its own engine says it's listening on, with its own token.
let ports = portsToTry(uid: getuid())

/// 8766 to 8775, starting at this user's own (`uid`: 501 is the first account made on a Mac) and going round.
func portsToTry(uid: uid_t) -> [Int] {
    let all = Array(8766...8775)
    let first = ((Int(uid) - 501) % all.count + all.count) % all.count
    return Array(all[first...] + all[..<first])
}
let python = resources.appendingPathComponent("python/bin/python3")
let engineLog = logs.appendingPathComponent("engine.log")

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

final class Engine {
    let token = newToken()
    private(set) var port: Int?
    private var process: Process?
    private var stdin: Pipe?
    /// Counts the starts, so a line from an engine started before this one is passed over.
    private var started = 0
    private var stopping = false
    private var readyBy: DispatchWorkItem?
    private var lastBusy: String?
    /// Where this start's output begins in engine.log, for the end of it to be shown if it stops.
    private var logFrom: UInt64 = 0

    /// Once it's listening, on the main queue.
    var onReady: ((Int) -> Void)?
    /// It ended, or never started, without the shell asking: whether it had been ready, and what's known of why.
    var onFailed: ((_ wasReady: Bool, _ why: String) -> Void)?
    /// A notification it sent, `{"t": "notify", "kind", "text", "rip"}`, on the main queue: Notifications.swift shows
    /// them.
    var onNotify: (([String: Any]) -> Void)?
    /// What's running, as it changes (`{"t": "activity", "busy"}`: Quitting.swift), on the main queue: a few words, or
    /// nil for nothing, as also once the engine has ended.
    var onActivity: ((String?) -> Void)?
    /// Whether a recording is being made, from its start until it's saved, as it changes (the same line's
    /// `recording`: MenuBar.swift), on the main queue; false once the engine has ended.
    var onRecording: ((Bool) -> Void)?
    /// How far an ID or a make has got, 0 to 1, as it changes (the same lines' `progress`: Dock.swift), on the main
    /// queue; nil while none is running, as also once the engine has ended.
    var onProgress: ((Double?) -> Void)?
    /// Files to show in the Finder, selected together (`{"t": "reveal", "paths"}`: Finder.swift), on the main queue.
    var onReveal: (([String]) -> Void)?

    /// System Settings' places for this Mac's macOS, from the ready line: each one's words and address, by name
    /// (SystemSettings.swift). Nil until the engine is ready.
    private(set) var settingsPlaces: [String: Any]?

    var pid: Int32? { process?.processIdentifier }
    var running: Bool { process?.isRunning ?? false }

    /// The engine's environment: the app's, with ffmpeg and ffprobe from the bundle first, and no Python settings
    /// from outside (a PYTHONPATH of the person's would reach into the bundle's Python).
    private func environment() -> [String: String] {
        var env = ProcessInfo.processInfo.environment.filter { !$0.key.hasPrefix("PYTHON") }
        env["PATH"] = resources.appendingPathComponent("bin").path + ":/usr/bin:/bin:/usr/sbin:/sbin"
        env["PYTHONDONTWRITEBYTECODE"] = "1"      // nothing is written inside a signed bundle
        env["PYTHONNOUSERSITE"] = "1"
        // `-m` would put the folder the app was started in first on the module path, so a leadertape package there
        // would run as the engine, with Leadertape's microphone permission. The record worker inherits this too.
        env["PYTHONSAFEPATH"] = "1"
        env["LEADERTAPE_TOKEN"] = token
        env["LEADERTAPE_MACOS"] = macOSVersion    // for System Settings' words and addresses (SystemSettings.swift)
        env.removeValue(forKey: "LEADERTAPE_FAKE_INPUT")
        #if CHECK_HOOKS
        env.removeValue(forKey: "LEADERTAPE_SHELL_INFO")
        #endif
        return env
    }

    /// Starts it, and waits a minute at most for it to say it's ready. Whatever goes wrong is said by `onFailed`.
    func start() {
        stopping = false
        port = nil
        started += 1
        let this = started
        let p = Process()
        do {
            try FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
            freshen(engineLog)
            if !FileManager.default.fileExists(atPath: engineLog.path) {
                FileManager.default.createFile(atPath: engineLog.path, contents: nil)
            }
            let log = try FileHandle(forWritingTo: engineLog)
            logFrom = log.seekToEndOfFile()

            let free = ports.first(where: portIsFree) ?? 0
            var args = ["-m", "leadertape", "serve", "--app", "--port", String(free)]
            if let fakeInput { args += ["--fake-input", fakeInput] }
            p.executableURL = python
            p.arguments = args
            p.environment = environment()
            let input = Pipe(), output = Pipe()
            p.standardInput = input
            p.standardOutput = output
            p.standardError = log
            // This start's output has a buffer of its own, which only its handler, on the pipe's queue, touches; each
            // whole line goes to the main queue, where it's read (`received`), unless the engine was started again.
            let lines = Lines()
            output.fileHandleForReading.readabilityHandler = { [weak self] h in
                let data = h.availableData
                if data.isEmpty { h.readabilityHandler = nil; return }
                let whole = lines.add(data)
                guard !whole.isEmpty else { return }
                DispatchQueue.main.async {
                    guard let self, self.started == this else { return }
                    whole.forEach(self.received)
                }
            }
            p.terminationHandler = { [weak self] p in
                DispatchQueue.main.async { self?.ended(p) }
            }
            try p.run()
            try? log.close()          // (the engine has its own copy)
            process = p
            stdin = input
            note("engine started, pid \(p.processIdentifier): \(args.joined(separator: " "))")
        } catch {
            note("engine didn't start: \(error)")
            onFailed?(false, "Leadertape's engine couldn't be started: \(error.localizedDescription)")
            return
        }
        let late = DispatchWorkItem { [weak self] in
            guard let self, self.process === p, self.port == nil else { return }
            note("engine not ready after 60 s: stopped")
            // Stopping can take some seconds (`stop`): waited for off the main queue, so the window doesn't freeze.
            let stopping = self.beginStopping()
            DispatchQueue.global(qos: .userInitiated).async {
                if let stopping { Engine.halt(stopping.process, stdin: stopping.stdin) }
                DispatchQueue.main.async { self.onFailed?(false, "Leadertape's engine didn't get ready within a minute.") }
            }
        }
        readyBy = late
        DispatchQueue.main.asyncAfter(deadline: .now() + 60, execute: late)
    }

    private func ended(_ p: Process) {
        note("engine exited: \(p.terminationStatus)")
        guard process === p else { return }
        process = nil
        onActivity?(nil)
        onRecording?(false)
        onProgress?(nil)
        readyBy?.cancel()
        if stopping { return }
        let wasReady = port != nil
        onFailed?(wasReady, wasReady ? "Leadertape's engine stopped." : "Leadertape's engine stopped before it was ready.")
    }

    /// A line the engine sent, on the main queue.
    private func received(_ line: Data) {
        guard let obj = try? JSONSerialization.jsonObject(with: line) as? [String: Any], let t = obj["t"] as? String
        else {
            note("engine said something that isn't a line for the shell: \(String(decoding: line, as: UTF8.self))")
            return
        }
        switch t {
        case "ready":
            guard let port = (obj["port"] as? NSNumber)?.intValue else { return }
            note("engine ready on port \(port), version \(obj["version"] ?? "?")")
            readyBy?.cancel()
            settingsPlaces = obj["settings"] as? [String: Any]
            self.port = port
            onReady?(port)
        case "notify":
            note("notification (\(obj["kind"] ?? "?")): \(obj["text"] ?? "")")
            onNotify?(obj)
        case "activity":
            let busy = obj["busy"] as? String, recording = obj["recording"] as? Bool ?? false
            let progress = (obj["progress"] as? NSNumber)?.doubleValue
            if busy != lastBusy { note("engine busy: \(busy ?? "no")") }       // (not each step of its progress)
            lastBusy = busy
            onActivity?(busy)
            onRecording?(recording)
            onProgress?(progress)
        case "reveal":
            let paths = (obj["paths"] as? [String] ?? []).filter { $0.hasPrefix("/") }
            guard !paths.isEmpty else { return }
            note("engine: show in the Finder, \(paths.joined(separator: ", "))")
            onReveal?(paths)
        default:
            note("engine sent \(t)")
        }
    }

    /// The end of what this start of the engine wrote to its log: at most `lines` lines.
    func logTail(lines: Int = 14) -> String {
        guard let h = try? FileHandle(forReadingFrom: engineLog) else { return "" }
        defer { try? h.close() }
        let end = h.seekToEndOfFile()
        let from = max(logFrom, end > 16_384 ? end - 16_384 : 0)
        h.seek(toFileOffset: from)
        let text = String(decoding: h.readDataToEndOfFile(), as: UTF8.self)
        return text.split(separator: "\n", omittingEmptySubsequences: false).suffix(lines + 1)
            .joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// Stops the engine as it asks to be: its stdin closed. It gives itself a few seconds to finish (a recording is
    /// kept); after 8 it's ended, and after 10 killed. Then anything it started and left running is ended too. On the
    /// main queue, which waits meanwhile: quitting needs that (the take is kept before the app exits).
    func stop() {
        guard let stopping = beginStopping() else { return }
        Engine.halt(stopping.process, stdin: stopping.stdin)
    }

    /// The engine is being stopped, by the shell (so its end isn't a failure, `ended`): what to wait for, if it's
    /// running. On the main queue.
    private func beginStopping() -> (process: Process, stdin: Pipe?)? {
        stopping = true
        readyBy?.cancel()
        guard let p = process, p.isRunning else { return nil }
        return (p, stdin)
    }

    /// `stop`'s waiting, on any queue: it touches nothing of the Engine's.
    private static func halt(_ p: Process, stdin: Pipe?) {
        let group = p.processIdentifier       // (Process makes the engine the leader of a process group of its own)
        try? stdin?.fileHandleForWriting.close()
        let deadline = Date().addingTimeInterval(8)
        while p.isRunning && Date() < deadline { usleep(50_000) }
        if p.isRunning {
            note("engine didn't stop within 8 s: ended")
            p.terminate()
            usleep(2_000_000)
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
        }
        endLeftOvers(group)
    }

    /// What the engine started is in its process group: the record worker, ffmpeg. They stop with it, but an ffmpeg
    /// making a file when the engine stopped would go on to the end of its track. Given 2 s to end by themselves,
    /// they're then ended, and after 1 more killed. (A group's number isn't given to another process while any of
    /// it is left, so this reaches nothing else.)
    private static func endLeftOvers(_ group: pid_t) {
        let alive = { kill(-group, 0) == 0 }
        let deadline = Date().addingTimeInterval(2)
        while alive() && Date() < deadline { usleep(50_000) }
        guard alive() else { return }
        note("the engine left something running: ended")
        kill(-group, SIGTERM)
        let killBy = Date().addingTimeInterval(1)
        while alive() && Date() < killBy { usleep(50_000) }
        if alive() { kill(-group, SIGKILL) }
    }
}

/// The engine's output, as it comes, made into whole lines: one for each start of it, used on its pipe's queue only.
final class Lines {
    private var pending = Data()

    /// The lines `data` finishes, without their newlines; what's after the last newline waits for the rest.
    func add(_ data: Data) -> [Data] {
        pending.append(data)
        var whole: [Data] = []
        while let nl = pending.firstIndex(of: 0x0A) {
            whole.append(Data(pending[pending.startIndex..<nl]))
            pending.removeSubrange(pending.startIndex...nl)
        }
        return whole
    }
}
