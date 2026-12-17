// The launch screen (Screens.swift): the title bar's mark and name in the middle of the window while Leadertape starts,
// then moved onto the page's own title once the page has drawn.

import AppKit
import Testing
@testable import Leadertape

@Test func theTitleWaitsInTheMiddleUnderTheTitleBar() {
    let place = TitlePlace.waiting(in: CGSize(width: 1320, height: 840))
    #expect(place == TitlePlace(centre: CGPoint(x: 660, y: 439), scale: 2.5))
}

@Test func theTitleLandsOnThePagesOwnAtItsZoom() {
    let window = CGSize(width: 1100, height: 700)
    #expect(TitlePlace.inTitleBar(of: window, zoom: 1) == TitlePlace(centre: CGPoint(x: 550, y: 18.5), scale: 1))
    #expect(TitlePlace.inTitleBar(of: window, zoom: 1.5) == TitlePlace(centre: CGPoint(x: 550, y: 27.75), scale: 1.5))
}

@MainActor @Test func theVersionIsSaidUnlessItIsntKnown() {
    let known = LaunchScreen(version: "1.1.0", fontFile: nil)
    #expect(known.version?.stringValue == "Version 1.1.0")
    #expect(known.accessibilityLabel() == "Leadertape 1.1.0 is starting")
    let unknown = LaunchScreen(version: "?", fontFile: nil)
    #expect(unknown.version == nil)
    #expect(unknown.accessibilityLabel() == "Leadertape is starting")
}

@MainActor @Test func theVersionIsCentredUnderTheTitle() throws {
    let screen = LaunchScreen(version: "1.1.0", fontFile: nil)
    screen.frame = NSRect(x: 0, y: 0, width: 1320, height: 840)
    screen.layoutSubtreeIfNeeded()
    let version = try #require(screen.version).frame
    #expect(abs(version.midX - 660) <= 1 && version.maxY == 840 - 439 - 34)
}

@Test func thePagesFontIsFoundWhateverItsHash() throws {
    let python = FileManager.default.temporaryDirectory.appendingPathComponent("leadertape-font-\(UUID().uuidString)")
    defer { try? FileManager.default.removeItem(at: python) }
    #expect(Palette.pageFontFile(in: python) == nil)
    let assets = python.appendingPathComponent("lib/python3.13/site-packages/leadertape/server/static/assets")
    try FileManager.default.createDirectory(at: assets, withIntermediateDirectories: true)
    for name in ["index-ZS5oYtyH.js", "jetbrains-mono-latin-ext-wght-normal-DBQx-q_a.woff2"] {
        try Data().write(to: assets.appendingPathComponent(name))
    }
    #expect(Palette.pageFontFile(in: python) == nil)             // (Latin Extended hasn't the letters)
    try Data().write(to: assets.appendingPathComponent("jetbrains-mono-latin-wght-normal-B9CIFXIH.woff2"))
    let found = Palette.pageFontFile(in: python)
    #expect(found?.lastPathComponent == "jetbrains-mono-latin-wght-normal-B9CIFXIH.woff2")
    // One that can't be read as a font: SF Mono, as without one.
    #expect(Palette.pageBold(13, from: found) == Palette.font(13, .bold))
    #expect(Palette.pageBold(13, from: nil) == Palette.font(13, .bold))
}

@MainActor @Test func theHandOffMovesTheTitleAndFadesTheRest() async throws {
    let screen = LaunchScreen(version: "1.1.0", fontFile: nil)
    screen.frame = NSRect(x: 0, y: 0, width: 1320, height: 840)
    var times = 0
    let began = Date()
    await withCheckedContinuation { over in
        screen.handOff(zoom: 1.25, still: false) { times += 1; over.resume() }
        screen.handOff(zoom: 1.25, still: false) { times += 1 }         // told twice: handed over once
        let move = screen.title.group.animation(forKey: "position") as? CABasicAnimation
        let scale = screen.title.group.animation(forKey: "transform.scale") as? CABasicAnimation
        #expect(move?.duration == 0.48 && scale?.duration == 0.48)
        #expect(scale?.fromValue as? CGFloat == 2.5 && scale?.toValue as? CGFloat == 1.25)
        let end = (move?.toValue as? NSValue)?.pointValue ?? .zero
        #expect(abs(end.x - 660) <= 0.5 && end.y == 840 - 18.5 * 1.25)
        #expect(screen.paper.layer?.animation(forKey: "fade")?.duration == 0.36)
        #expect(screen.version?.layer?.animation(forKey: "fade")?.duration == 0.16)
        #expect(screen.layer?.animation(forKey: "fade") == nil)
    }
    #expect(times == 1 && screen.leaving && Date().timeIntervalSince(began) >= 0.57)
}

@MainActor @Test func underReduceMotionItOnlyFades() async {
    let screen = LaunchScreen(version: "1.1.0", fontFile: nil)
    screen.frame = NSRect(x: 0, y: 0, width: 1320, height: 840)
    await withCheckedContinuation { over in
        screen.handOff(zoom: 1, still: true) { over.resume() }
        #expect(screen.layer?.animation(forKey: "fade")?.duration == 0.2)
        #expect(screen.title.group.animationKeys() == nil && screen.paper.layer?.animation(forKey: "fade") == nil)
    }
}
