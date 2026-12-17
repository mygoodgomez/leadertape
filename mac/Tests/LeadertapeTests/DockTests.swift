// The Dock icon's bar (Dock.swift) steps a whole tick at a time, as the page's `ProgressBar` does: the sums of
// `DockTicks`, which `DockBar` draws by.

import AppKit
import Testing
@testable import Leadertape

@Test func asManyWholeTicksAsFitCentred() {
    // n ticks take 6n − 2: 15 take 88, the spare (at most 5) split between the ends, rounded down at the start.
    for (width, fit, start) in [(88, 15, 0), (89, 15, 0), (90, 15, 1), (93, 15, 2), (94, 16, 0), (4, 1, 0), (3, 0, 0)]
        as [(CGFloat, Int, CGFloat)] {
        let ticks = DockTicks(width: width, fraction: 1)
        #expect(ticks.fit == fit && ticks.start == start, "\(width) wide")
    }
    for width in stride(from: CGFloat(10), through: 200, by: 1) {
        let ticks = DockTicks(width: width, fraction: 1)
        let row = CGFloat(ticks.fit) * 6 - 2, spare = width - row
        #expect(spare >= 0 && spare <= 5 && (spare - 2 * ticks.start == 0 || spare - 2 * ticks.start == 1), "\(width) wide")
    }
}

@Test func oneTickOnceStartedAndAllOnlyAtTheEnd() {
    let lit = { (fraction: Double) in DockTicks(width: 90, fraction: fraction).lit }    // 15 ticks
    #expect(lit(0) == 0 && lit(-0.5) == 0)
    #expect(lit(0.0001) == 1 && lit(0.01) == 1 && lit(1.0 / 15) == 1)
    #expect(lit(2.0 / 15 - 0.001) == 1 && lit(2.0 / 15 + 0.001) == 2)       // rounded down
    #expect(lit(0.5) == 7)
    #expect(lit(14.5 / 15) == 14 && lit(0.9999) == 14 && lit(1 - .ulpOfOne) == 14)
    #expect(lit(1) == 15 && lit(1.5) == 15)
}

@Test func theDockIconsBarHoldsAboutFifteenTicks() {
    let bar = DockBar(frame: NSRect(x: 0, y: 0, width: 128, height: 128))
    #expect(bar.ticks(at: 1) == DockTicks(width: 90, fraction: 1))
    #expect(bar.ticks(at: 0.3).lit == 4)
}
