// Progress on the Dock icon (docs/mac-app.md, “Files from the Finder, the Dock and the window”): while a rip is ID'ing
// tracks or making files, a bar under the icon, filled as far as the engine says it has got (the `progress` of its
// `activity` lines: server/shell.py), and gone when nothing's running. Only while "Show progress on the Dock icon" is
// on (Settings › General › The app), and at once as it's switched. No badge. A recording has no bar: it has no end to
// go by, and the menu bar item is its.
//
// The bar is drawn as the page draws its own (`ProgressBar` in web/src/ui.tsx): orange upright ticks in a hairline
// box, in the page's colours, each tick whole or not at all, so the bar steps a tick at a time (`DockTicks`). What it
// reports (`shown`, `values`) is the engine's fraction all the same: only the drawing is stepped.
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
            // Drawn when it comes, then only when a tick more (or fewer) is lit: most of the engine's hundredths
            // light none.
            let redraw: Bool
            if let bar {
                redraw = bar.ticks(at: now).lit != bar.ticks(at: bar.fraction).lit
                bar.fraction = now
            } else {
                let made = DockBar(frame: NSRect(origin: .zero, size: tile.size))
                made.fraction = now
                bar = made
                tile.contentView = made
                came += 1
                note("Dock progress shown")
                redraw = true
            }
            values.append(now)
            shown = now
            if redraw { tile.display() }
        } else {
            tile.contentView = nil
            bar = nil
            note("Dock progress gone")
            shown = nil
            tile.display()
        }
        changed()
    }

    /// For the info file.
    var info: [String: Any] {
        ["bar": shown ?? NSNull(), "came": came, "values": values, "switch": appSwitches[.dockProgress]]
    }
}

/// The bar's ticks, as the page's `ProgressBar` has them: a tick is 4 wide, then a gap of 2, at every size. `fit`,
/// how many whole ticks fit in the box's inside, `width` wide (n of them take 6n − 2: no gap after the last); `start`,
/// where that row starts, from the inside's left edge, centred to the whole point (the spare, at most 5, split
/// between the two ends); `lit`, how many of them `fraction` lights: rounded down, but one as soon as it has started
/// (above 0) and all only once it's done (1), so it never looks finished early.
struct DockTicks: Equatable {
    static let tick: CGFloat = 4, gap: CGFloat = 2
    let fit: Int
    let lit: Int
    let start: CGFloat

    init(width: CGFloat, fraction: Double) {
        let step = Self.tick + Self.gap
        fit = max(0, Int(((width + Self.gap) / step).rounded(.down)))
        start = fit == 0 ? 0 : ((width - (CGFloat(fit) * step - Self.gap)) / 2).rounded(.down)
        let f = min(1, max(0, fraction))
        let down = Int((f * Double(fit)).rounded(.down))
        lit = f <= 0 || fit == 0 ? 0 : f >= 1 ? fit : max(1, min(fit - 1, down))
    }
}

/// The app's icon, with the bar across its foot.
final class DockBar: NSView {
    var fraction: Double = 0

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
        let inside = inside, ticks = ticks(at: fraction)
        Palette.accent.setFill()
        for i in 0..<ticks.lit {
            NSRect(x: inside.minX + ticks.start + CGFloat(i) * (DockTicks.tick + DockTicks.gap), y: inside.minY,
                   width: DockTicks.tick, height: inside.height).fill()
        }
    }
}
