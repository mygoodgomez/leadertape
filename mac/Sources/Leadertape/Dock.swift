// Progress on the Dock icon (docs/mac-app.md, “Files from the Finder, the Dock and the window”): while a rip is ID'ing
// tracks or making files, a bar under the icon, filled as far as the engine says it has got (the `progress` of its
// `activity` lines: server/shell.py), and gone when nothing's running. Only while "Show progress on the Dock icon" is
// on (Settings › General › The app), and at once as it's switched. No badge. A recording has no bar: it has no end to
// go by, and the menu bar item is its.
//
// The bar is drawn as the page draws its own (`ProgressBar` in web/src/ui.tsx): orange upright ticks in a hairline
// box, in the page's colours, each tick whole or not at all (`DockTicks`), and never more than one lit at once: when
// how far it has got jumps, the bar catches up a tick at a time (`TickPacer`, as the page's own in web/src/ticks.ts).
// What it reports (`shown`, `values`) is the engine's fraction all the same: only the drawing is stepped.
//
// A launch for mac/check.sh (LEADERTAPE_UNSEEN) is an accessory app, with no Dock icon: what the bar would show is
// written into the info file (`finder.dock`), as it's drawn.

import AppKit

final class DockProgress {
    /// How far the engine says a rip has got, or nil while none is running.
    private var engineSays: Double?
    /// What the bar shows now, or nil while there's none.
    private(set) var shown: Double?
    /// How many times the bar has come, and each value it has shown: for mac/check.sh.
    private(set) var came = 0
    private(set) var values: [Double] = []
    private var bar: DockBar?
    /// The ticks the bar shows, catching up on `shown` a tick at a time, and the timer of its next step.
    private var pacer = TickPacer()
    private var stepper: Timer?
    /// Called each time what's shown changes.
    var changed: () -> Void = {}

    /// Called once at launch: the switch obeyed as it's switched.
    func start() {
        appSwitches.observe(.dockProgress) { [weak self] on in
            note("Dock progress \(on ? "on" : "off")")
            self?.update()
        }
    }

    /// The engine's `progress`: a fraction while a rip is ID'ing tracks or making files, nil otherwise (and once it
    /// has ended).
    func engine(_ progress: Double?) {
        engineSays = progress.map { min(1, max(0, $0)) }
        update()
    }

    private func update() {
        let now = appSwitches[.dockProgress] ? engineSays : nil
        guard now != shown else { return }
        let tile = NSApp.dockTile
        if let now {
            let fresh = bar == nil
            if fresh {
                let made = DockBar(frame: NSRect(origin: .zero, size: tile.size))
                bar = made
                pacer = TickPacer()
                pacer.fit(made.ticks(at: 1).fit)
                tile.contentView = made
                came += 1
                note("Dock progress shown")
            }
            values.append(now)
            shown = now
            pacer.report(now, at: ProcessInfo.processInfo.systemUptime)
            draw(fresh)
        } else {
            stepper?.invalidate()
            stepper = nil
            tile.contentView = nil
            bar = nil
            note("Dock progress gone")
            shown = nil
            tile.display()
        }
        changed()
    }

    /// The ticks the pacer has lit drawn, when they've changed (most of the engine's hundredths light none) or the
    /// bar has just come; then the next tick's step set going, if it's behind.
    private func draw(_ anyway: Bool = false) {
        stepper?.invalidate()
        stepper = nil
        guard let bar else { return }
        if anyway || bar.lit != pacer.lit {
            bar.lit = pacer.lit
            NSApp.dockTile.display()
        }
        guard let due = pacer.due else { return }
        let timer = Timer(timeInterval: max(0, due - ProcessInfo.processInfo.systemUptime), repeats: false) { [weak self] _ in
            guard let self else { return }
            self.pacer.step(at: ProcessInfo.processInfo.systemUptime)
            self.draw()
        }
        RunLoop.main.add(timer, forMode: .common)
        stepper = timer
    }

    /// For the info file.
    var info: [String: Any] {
        ["bar": shown ?? NSNull(), "came": came, "values": values, "switch": appSwitches[.dockProgress]]
    }
}

/// The bar's ticks, as the page's `ProgressBar` has them: a tick is 4 wide, then a gap of 2, at every size. `fit`,
/// how many whole ticks fit in the box's inside, `width` wide (n of them take 6n − 2: no gap after the last); `start`,
/// where that row starts, from the inside's left edge, centred to the whole point (the spare, at most 5, split
/// between the two ends); `lit`, how many of them `fraction` lights (`DockTicks.lit`).
struct DockTicks: Equatable {
    static let tick: CGFloat = 4, gap: CGFloat = 2
    let fit: Int
    let lit: Int
    let start: CGFloat

    init(width: CGFloat, fraction: Double) {
        let step = Self.tick + Self.gap
        fit = max(0, Int(((width + Self.gap) / step).rounded(.down)))
        start = fit == 0 ? 0 : ((width - (CGFloat(fit) * step - Self.gap)) / 2).rounded(.down)
        lit = Self.lit(fraction, of: fit)
    }

    /// How many of `fit` ticks `fraction` lights: rounded down, but one as soon as it has started (above 0) and all
    /// only once it's done (1), so it never looks finished early. (web/src/ticks.ts's `ticksLit`.)
    static func lit(_ fraction: Double, of fit: Int) -> Int {
        let f = min(1, max(0, fraction))
        if f <= 0 || fit <= 0 { return 0 }
        if f >= 1 { return fit }
        return max(1, min(fit - 1, Int((f * Double(fit)).rounded(.down))))
    }
}

/// The ticks a bar shows (`lit`), catching up a whole tick at a time on how far it has got, never more than one at
/// once, as the page's bar does (web/src/ticks.ts's `TickPacer`: the same rules and numbers). The engine reports in
/// jumps (a track made, a step done), so when the ticks a report lights are several more than are shown, they're
/// stepped in evenly over the first `spread` of the wait for the next report, judged from how far apart the reports
/// have come (mostly the latest gap: three parts to the wait judged before's one), at least `fastest` and at most
/// `slowest` apart. A report that comes
/// before the bar has caught up sets a new target, and the stepping goes on from the tick it's at. Done (1), with no
/// next report to wait for, steps the rest in at `fastest`. Fewer ticks than are shown (a new run) are shown at
/// once, as is the first report: a bar that comes shows how far it has got.
///
/// Times are in seconds, from a steady clock. Its owner calls `fit` as the count of ticks that fit changes, `report`
/// as the fraction changes, and `step` at `due`.
struct TickPacer {
    /// The shortest and longest time between two ticks while the bar catches up. The shortest is more than a
    /// frame, so no two ticks are ever drawn at once.
    static let fastest: TimeInterval = 0.03, slowest: TimeInterval = 0.25
    /// The part of the wait for the next report a jump is stepped in over: the bar catches up early and waits there,
    /// close to how far it has really got, rather than a whole report behind.
    static let spread = 1.0 / 3

    private(set) var lit = 0
    private var fits = 0
    private var fraction: Double?
    private var reported: TimeInterval = 0   // when the last report came
    private var wait: TimeInterval?          // how far apart the reports have come
    private var stepped = -TimeInterval.infinity     // when the last tick was lit
    private(set) var every = fastest         // how far apart the ticks go, catching up on the last report

    /// The ticks how far it has got lights.
    var target: Int { DockTicks.lit(fraction ?? 0, of: fits) }

    /// When the next tick is lit, or nil while the bar has caught up: `every` after the last, and at once (when the
    /// report came) after a while caught up.
    var due: TimeInterval? { lit < target ? max(stepped + every, reported) : nil }

    mutating func report(_ fraction: Double, at now: TimeInterval) {
        let f = min(1, max(0, fraction))
        guard f != self.fraction else { return }
        defer { reported = now }
        guard self.fraction != nil else {
            self.fraction = f
            lit = target
            return
        }
        let gap = now - reported, wait = self.wait.map { ($0 + 3 * gap) / 4 } ?? gap
        self.wait = wait
        self.fraction = f
        let behind = target - lit
        if behind < 0 {
            lit = target
        } else if behind > 0 {
            every = f >= 1 ? Self.fastest : min(Self.slowest, max(Self.fastest, wait * Self.spread / Double(behind)))
        }
    }

    /// `n` ticks fit the bar now. Caught up, it's caught up at the new count; otherwise what's shown is scaled to it
    /// (rounded down, still one once there was one, never past the target), and goes on stepping from there.
    mutating func fit(_ n: Int) {
        guard n != fits else { return }
        let old = fits, caughtUp = lit >= target
        fits = n
        if old <= 0 || fraction == nil || caughtUp {
            lit = target
        } else {
            lit = min(target, max(lit > 0 ? 1 : 0, lit * n / old))
        }
    }

    /// One tick more, if it's behind.
    mutating func step(at now: TimeInterval) {
        guard lit < target else { return }
        lit += 1
        stepped = now
    }
}

/// The app's icon, with the bar across its foot.
final class DockBar: NSView {
    /// How many ticks are lit (`TickPacer`'s).
    var lit = 0

    /// The bar's box, and inside its hairline, the room for the ticks.
    private var box: NSRect {
        let w = bounds.width, h = bounds.height
        return NSRect(x: w * 0.13, y: h * 0.07, width: w * 0.74, height: max(8, h * 0.12)).integral
    }
    private var inside: NSRect { box.insetBy(dx: 3, dy: 3) }

    /// The ticks the bar shows at `fraction`.
    func ticks(at fraction: Double) -> DockTicks { DockTicks(width: inside.width, fraction: fraction) }

    override func draw(_ dirtyRect: NSRect) {
        NSApp.applicationIconImage?.draw(in: bounds)
        let box = box
        Palette.panel.setFill()
        box.fill()
        Palette.ink.setStroke()
        let edge = NSBezierPath(rect: box.insetBy(dx: 1, dy: 1))
        edge.lineWidth = 2
        edge.stroke()
        // Whole ticks, as far as it's got: 4 of orange, 2 of the box, as the page's 4 and 2 px.
        let inside = inside, ticks = ticks(at: 1)
        Palette.accent.setFill()
        for i in 0..<min(lit, ticks.fit) {
            NSRect(x: inside.minX + ticks.start + CGFloat(i) * (DockTicks.tick + DockTicks.gap), y: inside.minY,
                   width: DockTicks.tick, height: inside.height).fill()
        }
    }
}
