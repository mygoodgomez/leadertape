// Progress on the Dock icon (docs/mac-app.md, “Files from the Finder, the Dock and the window”): while a rip is ID'ing
// tracks or making files, a bar under the icon, filled as far as the engine says it has got (the `progress` of its
// `activity` lines: server/shell.py), and gone when nothing's running. Only while "Show progress on the Dock icon" is
// on (Settings › General › The app), and at once as it's switched. No badge. A recording has no bar: it has no end to
// go by, and the menu bar item is its.
//
// The bar is drawn as the page draws its own (`ProgressBar` in web/src/ui.tsx): orange upright stripes in a hairline
// box, in the page's colours.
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
            if bar == nil {
                bar = DockBar(frame: NSRect(origin: .zero, size: tile.size))
                tile.contentView = bar
                came += 1
                note("Dock progress shown")
            }
            bar?.fraction = now
            values.append(now)
        } else {
            tile.contentView = nil
            bar = nil
            note("Dock progress gone")
        }
        shown = now
        tile.display()
        changed()
    }

    /// For the info file.
    var info: [String: Any] {
        ["bar": shown ?? NSNull(), "came": came, "values": values, "switch": appSwitches[.dockProgress]]
    }
}

/// The app's icon, with the bar across its foot.
final class DockBar: NSView {
    var fraction: Double = 0

    override func draw(_ dirtyRect: NSRect) {
        NSApp.applicationIconImage?.draw(in: bounds)
        let w = bounds.width, h = bounds.height
        let box = NSRect(x: w * 0.13, y: h * 0.07, width: w * 0.74, height: max(8, h * 0.12)).integral
        Palette.panel.setFill()
        box.fill()
        Palette.ink.setStroke()
        let edge = NSBezierPath(rect: box.insetBy(dx: 1, dy: 1))
        edge.lineWidth = 2
        edge.stroke()
        // Upright stripes, as far as it's got: 4 of orange, 2 of the box, as the page's 4 and 2 px.
        let inside = box.insetBy(dx: 3, dy: 3)
        let end = inside.minX + inside.width * CGFloat(min(1, max(0, fraction)))
        Palette.accent.setFill()
        var x = inside.minX
        while x < end {
            NSRect(x: x, y: inside.minY, width: min(4, end - x), height: inside.height).fill()
            x += 6
        }
    }
}
