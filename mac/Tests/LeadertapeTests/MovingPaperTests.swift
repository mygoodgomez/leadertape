// The launch screen's moving dots (Screens.swift) pick which dots turn into characters, and which characters, with
// the same numbers as the page's (web/src/Paper.tsx), so the two look the same: these are the page's, worked out
// in a browser.

import Testing
@testable import Leadertape

@Test func theHashIsThePagesOwn() {
    #expect(MovingPaper.hash(0, 0, 0) == 0)
    #expect(MovingPaper.hash(1, 2, 3) == 0.3797727196943015)
    #expect(MovingPaper.hash(82, 52, 1234) == 0.789750489871949)
    #expect(MovingPaper.hash(7, 0, 99999) == 0.15869834297336638)
}
