// The Dock icon's bar (Dock.swift) steps a whole tick at a time, as the page's `ProgressBar` does: the sums of
// `DockTicks`, which `DockBar` draws by; and catches up on how far it has got one tick at a time (`TickPacer`).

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

// `TickPacer`: the bar catches up a whole tick at a time, never more than one at once.

/// Steps `pacer` at each time it's due until it has caught up, or `until`: the times each tick was lit. Each step
/// lights exactly one tick.
private func catchUp(_ pacer: inout TickPacer, until end: TimeInterval = .infinity) -> [TimeInterval] {
    var times: [TimeInterval] = []
    while let due = pacer.due, due <= end {
        let before = pacer.lit
        pacer.step(at: due)
        #expect(pacer.lit == before + 1)
        times.append(due)
    }
    return times
}

@Test func theFirstReportShowsHowFarItHasGotAndATickMoreIsAtOnce() {
    var pacer = TickPacer()
    pacer.fit(15)
    pacer.report(0.5, at: 100)                          // a bar that comes mid-way shows how far it has got
    #expect(pacer.lit == 7 && pacer.due == nil)
    pacer.report(0.52, at: 100.5)                       // the same tick: nothing to do
    #expect(pacer.lit == 7 && pacer.due == nil)
    pacer.report(8.5 / 15, at: 101)                     // one tick more, after a while caught up: at once
    #expect(pacer.lit == 7 && pacer.target == 8 && pacer.due == 101)
    #expect(catchUp(&pacer) == [101] && pacer.lit == 8)
}

@Test func aJumpIsSteppedInOneTickAtATimeOverAThirdOfTheWait() {
    var pacer = TickPacer()
    pacer.fit(100)
    pacer.report(0.1, at: 0)
    pacer.report(0.11, at: 3)                           // reports 3 s apart
    _ = catchUp(&pacer)
    pacer.report(0.12, at: 6)
    _ = catchUp(&pacer)
    #expect(pacer.lit == 12)
    pacer.report(0.22, at: 9)                           // 10 ticks more, over a third of 3 s: one each 0.1 s
    #expect(pacer.lit == 12 && pacer.target == 22)
    #expect(abs(pacer.every - 0.1) < 1e-9)
    let times = catchUp(&pacer)
    #expect(times.count == 10 && pacer.lit == 22 && pacer.due == nil)
    #expect(times.first == 9)
    for (a, b) in zip(times, times.dropFirst()) { #expect(abs(b - a - 0.1) < 1e-9) }
    #expect(times.last! < 10)                           // caught up a third of the way to the next report
}

@Test func theWaitIsJudgedFromHowFarApartTheReportsHaveCome() {
    var pacer = TickPacer()
    pacer.fit(100)
    pacer.report(0.1, at: 0)
    pacer.report(0.15, at: 3)                           // 3 s apart: 5 ticks over 1 s
    #expect(abs(pacer.every - 0.2) < 1e-9)
    _ = catchUp(&pacer)
    pacer.report(0.25, at: 7)                           // 4 s apart, 3 parts to 3 s's 1: 10 over ⅓ of 3.75 s
    #expect(abs(pacer.every - 0.125) < 1e-9)
}

@Test func theTicksNeitherRaceNorStall() {
    var pacer = TickPacer()
    pacer.fit(150)
    pacer.report(0.01, at: 0)
    pacer.report(0.02, at: 0.01)                        // reports 10 ms apart
    pacer.report(0.9, at: 0.02)
    #expect(pacer.every == TickPacer.fastest)
    let fast = catchUp(&pacer)
    #expect(fast.count == 134 && pacer.lit == 135)
    for (a, b) in zip(fast, fast.dropFirst()) { #expect(b - a >= TickPacer.fastest - 1e-9) }
    var slow = TickPacer()
    slow.fit(15)
    slow.report(0.1, at: 0)
    slow.report(0.11, at: 300)                          // five minutes apart
    slow.report(0.5, at: 300.1)
    #expect(slow.every == TickPacer.slowest)
    let times = catchUp(&slow)
    #expect(times.count == 6 && times.last! - 300.1 <= 5 * TickPacer.slowest + 1e-9)
}

@Test func aReportBeforeItHasCaughtUpGoesOnFromTheTickItsAt() {
    var pacer = TickPacer()
    pacer.fit(100)
    pacer.report(0.1, at: 0)
    pacer.report(0.11, at: 0.5)
    _ = catchUp(&pacer)
    pacer.report(0.3, at: 1)                            // 19 ticks more
    let part = catchUp(&pacer, until: 1.2)
    let at = pacer.lit
    #expect(part.count > 1 && at > 11 && at < 30)
    pacer.report(0.6, at: 1.2)                          // a new target on the way: no jump
    #expect(pacer.lit == at && pacer.target == 60)
    #expect(pacer.due! > part.last!)
    let rest = catchUp(&pacer)
    #expect(rest.count == 60 - at && pacer.lit == 60)
}

@Test func doneStepsTheRestInQuicklyStillOneAtATime() {
    var pacer = TickPacer()
    pacer.fit(15)
    pacer.report(0.2, at: 0)
    pacer.report(0.3, at: 20)                           // reports far apart: slow
    _ = catchUp(&pacer)
    pacer.report(1, at: 25)
    #expect(pacer.lit == 4 && pacer.target == 15 && pacer.every == TickPacer.fastest)
    let times = catchUp(&pacer)
    #expect(times.count == 11 && pacer.lit == 15)
    #expect(times.last! - 25 < 0.5)
}

@Test func aNewRunGoesStraightBack() {
    var pacer = TickPacer()
    pacer.fit(15)
    pacer.report(1, at: 0)
    #expect(pacer.lit == 15)
    pacer.report(0.02, at: 1)
    #expect(pacer.lit == 1 && pacer.due == nil)
    pacer.report(0, at: 2)
    #expect(pacer.lit == 0)
}

@Test func aNewCountOfTicksKeepsItCaughtUpOrScalesWhatsShown() {
    var pacer = TickPacer()
    pacer.fit(100)
    pacer.report(0.5, at: 0)
    pacer.fit(150)                                      // caught up: caught up at the new count
    #expect(pacer.lit == 75 && pacer.due == nil)
    pacer.report(0.51, at: 0.5)
    _ = catchUp(&pacer)
    pacer.report(0.9, at: 1)                            // behind: 76 of 135
    #expect(pacer.lit == 76)
    pacer.fit(100)                                      // scaled, rounded down: 50 of 90
    #expect(pacer.lit == 50 && pacer.target == 90)
    pacer.fit(1)
    #expect(pacer.lit == 1 && pacer.target == 1)
}

