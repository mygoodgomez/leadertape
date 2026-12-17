// What the window shows when it isn't showing the page: the launch screen, while the engine starts, and the screen
// for an engine that didn't start or stopped. Both in the page's own look (web/src/index.css): the dotted paper,
// the mark, ink hairlines, square corners, one monospaced face. The launch screen has the title bar's mark and name,
// larger, with the version under them, on dots that move as the page's do (web/src/moving-paper.js), livelier; once
// the page has drawn, the mark and name shrink up into the title bar, onto the page's own, as the page fades in.

import AppKit
import CoreText

/// The page's colours, light and dark, following the window's appearance (which follows the page's theme).
enum Palette {
    private static func pair(_ light: UInt32, _ dark: UInt32, alpha: (CGFloat, CGFloat) = (1, 1)) -> NSColor {
        func rgb(_ v: UInt32, _ a: CGFloat) -> NSColor {
            NSColor(srgbRed: CGFloat((v >> 16) & 0xff) / 255, green: CGFloat((v >> 8) & 0xff) / 255,
                    blue: CGFloat(v & 0xff) / 255, alpha: a)
        }
        return NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? rgb(dark, alpha.1) : rgb(light, alpha.0)
        }
    }
    static let paper = pair(0xf2f2f0, 0x0b0b0b)
    static let panel = pair(0xfafaf9, 0x121212)
    static let ink = pair(0x111111, 0xececea)
    static let ink2 = pair(0x3d3d3d, 0xc2c2c0)
    static let mute = pair(0x6b6b6b, 0x8e8e8c)
    static let dot = pair(0x000000, 0xffffff, alpha: (0.14, 0.09))
    static let accent = pair(0xff4f00, 0xff5a1a)

    static func font(_ size: CGFloat, _ weight: NSFont.Weight = .regular) -> NSFont {
        .monospacedSystemFont(ofSize: size, weight: weight)
    }

    /// The bold of the page's own face, JetBrains Mono, for the launch screen's name, which lands on the page's: from
    /// the page's own font file, as the engine serves it. SF Mono's bold if it can't be found or loaded.
    static func pageBold(_ size: CGFloat, from file: URL?) -> NSFont {
        guard let file else { return font(size, .bold) }
        CTFontManagerRegisterFontsForURL(file as CFURL, .process, nil)         // (no matter if it was already)
        guard let face = (CTFontManagerCreateFontDescriptorsFromURL(file as CFURL) as? [CTFontDescriptor])?.first else {
            return font(size, .bold)
        }
        let weight = NSNumber(value: 0x77676874)                               // “wght”, the variable font's one axis
        return CTFontCreateWithFontDescriptor(CTFontDescriptorCreateCopyWithVariation(face, weight, 700), size, nil) as NSFont
    }

    /// The page's font file among the engine's, in `python` (the app's Resources/python): its name ends in a hash that
    /// changes with each build of the page.
    static func pageFontFile(in python: URL) -> URL? {
        let files = FileManager.default
        func inside(_ folder: URL) -> [URL] {
            (try? files.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        }
        for lib in inside(python.appendingPathComponent("lib")) where lib.lastPathComponent.hasPrefix("python3") {
            let assets = lib.appendingPathComponent("site-packages/leadertape/server/static/assets")
            if let file = inside(assets).first(where: {
                $0.lastPathComponent.hasPrefix("jetbrains-mono-latin-wght-normal-") && $0.pathExtension == "woff2"
            }) { return file }
        }
        return nil
    }
}

/// The page's paper: a dot every 16 points. Pressed anywhere, it moves the window: there's nothing on it to click.
class Paper: NSView {
    override var isFlipped: Bool { true }
    override func mouseDown(with event: NSEvent) { window?.performDrag(with: event) }

    override func draw(_ dirtyRect: NSRect) {
        Palette.paper.setFill()
        dirtyRect.fill()
        Palette.dot.setFill()
        let step: CGFloat = 16, r: CGFloat = 0.85
        var y = (dirtyRect.minY / step).rounded(.down) * step
        while y <= dirtyRect.maxY + step {
            var x = (dirtyRect.minX / step).rounded(.down) * step
            while x <= dirtyRect.maxX + step {
                NSBezierPath(ovalIn: NSRect(x: x - r, y: y - r, width: 2 * r, height: 2 * r)).fill()
                x += step
            }
            y += step
        }
    }

    override func viewDidChangeEffectiveAppearance() { needsDisplay = true }
}

/// The mark, drawn on its 16-unit grid as the page draws it (`Mark` in web/src/ui.tsx).
final class MarkView: NSView {
    private static let ink: [(CGFloat, CGFloat, CGFloat, CGFloat)] = [
        (6, 1, 2, 1), (4, 2, 2, 1), (3, 3, 1, 1), (2, 4, 1, 2), (1, 6, 1, 4), (2, 10, 1, 2), (3, 12, 1, 1),
        (4, 13, 2, 1), (6, 14, 2, 1), (9, 1, 1, 14), (11, 2, 1, 12), (13, 4, 1, 8),
    ]
    override var isFlipped: Bool { true }

    override func draw(_ dirtyRect: NSRect) { Self.paint(in: bounds) }

    /// The mark in `box`, in whatever flipped context is being drawn in.
    static func paint(in box: NSRect) {
        let u = box.width / 16
        func fill(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) {
            NSRect(x: box.minX + x * u, y: box.minY + y * u, width: w * u, height: h * u).fill()
        }
        Palette.ink.setFill()
        for (x, y, w, h) in ink { fill(x, y, w, h) }
        Palette.accent.setFill()
        fill(6, 6, 2, 4)
    }

    override func viewDidChangeEffectiveAppearance() { needsDisplay = true }
}

/// Where the launch screen has the title bar's mark and name: their centre, from the window's top left, and how many
/// times the title bar's own size they are.
struct TitlePlace: Equatable {
    var centre: CGPoint
    var scale: CGFloat

    /// While Leadertape starts: 2.5 times the size, in the middle of the window under its 38pt title bar.
    static func waiting(in window: CGSize) -> TitlePlace {
        TitlePlace(centre: CGPoint(x: window.width / 2, y: 38 + (window.height - 38) / 2), scale: 2.5)
    }

    /// Where the page has its own, at its zoom: in the middle of the title bar, whatever's on either side.
    static func inTitleBar(of window: CGSize, zoom: CGFloat) -> TitlePlace {
        TitlePlace(centre: CGPoint(x: window.width / 2, y: 18.5 * zoom), scale: zoom)
    }
}

/// The title bar's mark and name, drawn as the page draws them (`TitleBar` in web/src/Shell.tsx), in a layer that's
/// moved and scaled as it is, so the name keeps its shape. The sizes are the page's at zoom 1, whose rem is 15px: a
/// 16px mark, a gap of half a rem, and the name at 0.875 rem, its letters 0.025 em closer.
final class LaunchTitle: NSView {
    /// What's drawn. Nothing in it animates by itself: only `land` does.
    final class Group: CALayer {
        var paint: (CGContext) -> Void = { _ in }
        override func draw(in ctx: CGContext) { paint(ctx) }
        override func action(forKey event: String) -> CAAction? { nil }
    }
    private static let mark: CGFloat = 16, gap: CGFloat = 7.5, size: CGFloat = 13.125, tracking: CGFloat = -0.025
    private static let height: CGFloat = 20, baseline: CGFloat = 14.5     // the name's baseline is 4.5 under the centre
    let font: NSFont
    let group = Group()
    private let name: CTLine

    init(fontFile: URL?) {
        font = Palette.pageBold(Self.size, from: fontFile)
        name = CTLineCreateWithAttributedString(NSAttributedString(string: "Leadertape", attributes: [
            .font: font, .kern: Self.tracking * Self.size,
            NSAttributedString.Key(kCTForegroundColorFromContextAttributeName as String): true,
        ]))
        super.init(frame: .zero)
        wantsLayer = true
        let width = Self.mark + Self.gap + CGFloat(CTLineGetTypographicBounds(name, nil, nil, nil))
        group.bounds = CGRect(x: 0, y: 0, width: width, height: Self.height)
        group.minificationFilter = .trilinear                 // drawn at its largest, and smooth as it shrinks
        group.paint = { [weak self] in self?.paint(in: $0) }
        layer?.addSublayer(group)
    }
    required init?(coder: NSCoder) { fatalError() }

    override func layout() {
        super.layout()
        let place = TitlePlace.waiting(in: bounds.size)
        group.position = position(place)
        group.transform = CATransform3DMakeScale(place.scale, place.scale, 1)
        sharpen()
    }
    override func viewDidChangeBackingProperties() { sharpen() }
    override func viewDidChangeEffectiveAppearance() { group.setNeedsDisplay() }

    private var pixels: CGFloat { window?.backingScaleFactor ?? NSScreen.main?.backingScaleFactor ?? 2 }
    private func sharpen() {
        let scale = pixels * TitlePlace.waiting(in: bounds.size).scale
        if group.contentsScale != scale || group.contents == nil {
            group.contentsScale = scale
            group.setNeedsDisplay()
        }
    }

    /// `place`'s centre in this view, whose y goes up; its left edge on a whole pixel, so the mark's edges are sharp.
    private func position(_ place: TitlePlace) -> CGPoint {
        let half = group.bounds.width * place.scale / 2
        let left = ((place.centre.x - half) * pixels).rounded() / pixels
        return CGPoint(x: left + half, y: bounds.height - place.centre.y)
    }

    private func paint(in ctx: CGContext) {
        ctx.translateBy(x: 0, y: Self.height)
        ctx.scaleBy(x: 1, y: -1)
        ctx.setShouldSmoothFonts(false)                       // as the page's text is (`antialiased`)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: ctx, flipped: true)
        effectiveAppearance.performAsCurrentDrawingAppearance {
            MarkView.paint(in: NSRect(x: 0, y: (Self.height - Self.mark) / 2, width: Self.mark, height: Self.mark))
            Palette.ink.setFill()
            ctx.textMatrix = CGAffineTransform(scaleX: 1, y: -1)
            ctx.textPosition = CGPoint(x: Self.mark + Self.gap, y: Self.baseline)
            CTLineDraw(name, ctx)
        }
        NSGraphicsContext.restoreGraphicsState()
    }

    /// Moves and shrinks to the page's own title at `zoom`, and is gone as it lands: the page's is there, and both at
    /// once would look bold.
    func land(zoom: CGFloat, over time: TimeInterval) {
        let start = group.convertTime(CACurrentMediaTime(), from: nil)
        let from = TitlePlace.waiting(in: bounds.size), to = TitlePlace.inTitleBar(of: bounds.size, zoom: zoom)
        func animate(_ key: String, _ a: Any, _ b: Any, at: TimeInterval, for time: TimeInterval) {
            let move = CABasicAnimation(keyPath: key)
            (move.fromValue, move.toValue, move.beginTime, move.duration) = (a, b, start + at, time)
            move.timingFunction = CAMediaTimingFunction(controlPoints: 0.65, 0, 0.35, 1)       // cubic, in and out
            move.fillMode = .forwards
            move.isRemovedOnCompletion = false
            group.add(move, forKey: key)
        }
        animate("position", NSValue(point: position(from)), NSValue(point: position(to)), at: 0, for: time)
        animate("transform.scale", from.scale, to.scale, at: 0, for: time)
        animate("opacity", 0, 0, at: time, for: 0.01)
    }
}

/// Shown from the moment the window opens until the page says it has drawn (`ready`), so there's no blank window
/// while Python starts: the title bar's mark and name, larger, and the version. Then `handOff` turns it into the page.
final class LaunchScreen: NSView {
    let paper = MovingPaper(frame: .zero)
    let title: LaunchTitle
    let version: NSTextField?
    private(set) var leaving = false

    convenience init() { self.init(version: appVersion, fontFile: Self.fontFile) }
    private static let fontFile = Palette.pageFontFile(in: resources.appendingPathComponent("python"))

    /// `version` is “?” when it isn't known: then it isn't said.
    init(version number: String, fontFile: URL?) {
        title = LaunchTitle(fontFile: fontFile)
        version = number == "?" ? nil : NSTextField(labelWithAttributedString: NSAttributedString(
            string: "Version \(number)", attributes: [.font: Palette.font(12), .foregroundColor: Palette.mute, .kern: 0.04 * 12]))
        super.init(frame: .zero)
        wantsLayer = true
        for view in [paper, version, title].compactMap({ $0 }) {
            view.wantsLayer = true
            addSubview(view)
        }
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel(number == "?" ? "Leadertape is starting" : "Leadertape \(number) is starting")
        setAccessibilityChildren([])
    }
    required init?(coder: NSCoder) { fatalError() }

    /// All of it is paper to press: it moves the window.
    override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
    override func mouseDown(with event: NSEvent) { window?.performDrag(with: event) }

    override func layout() {
        super.layout()
        paper.frame = bounds
        title.frame = bounds
        guard let version else { return }
        let size = version.fittingSize, centre = TitlePlace.waiting(in: bounds.size).centre
        version.frame = NSRect(x: centre.x - size.width / 2, y: bounds.height - centre.y - 34 - size.height,
                               width: size.width, height: size.height)
    }

    /// The page has drawn: the version goes, the mark and name move up into the title bar, onto the page's own, and
    /// the paper fades off the page. Under Reduce motion nothing moves: all of it fades. Then `done`, once.
    func handOff(zoom: CGFloat, still: Bool = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion,
                 done: @escaping () -> Void) {
        guard !leaving else { return }
        leaving = true
        layoutSubtreeIfNeeded()
        if still {
            fade(self, after: 0, over: 0.2)
        } else {
            if let version { fade(version, after: 0, over: 0.16) }
            title.land(zoom: zoom, over: 0.48)
            fade(paper, after: 0.22, over: 0.36)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + (still ? 0.2 : 0.58), execute: done)
    }

    private func fade(_ view: NSView, after wait: TimeInterval, over time: TimeInterval) {
        guard let layer = view.layer else { return }
        let fade = CABasicAnimation(keyPath: "opacity")
        (fade.fromValue, fade.toValue, fade.duration) = (1, 0, time)
        fade.beginTime = layer.convertTime(CACurrentMediaTime(), from: nil) + wait
        fade.timingFunction = CAMediaTimingFunction(controlPoints: 0.33, 1, 0.68, 1)           // cubic, out
        fade.fillMode = .forwards                              // gone until the launch screen is taken away
        fade.isRemovedOnCompletion = false
        layer.add(fade, forKey: "fade")
    }
}

/// The paper's dots moving as the page's do when it has just opened (moving-paper.js, at its liveliest, and the
/// same sums): haze, each dot's brightness drifting in large soft patches that slide across, and static, single dots
/// turning into a character for under a second, as rarely as on the page. The haze is livelier than the page's
/// calm: it's there while Leadertape starts, and the page settles from this to its calm. Still, as Paper draws it,
/// under the system's Reduce motion, as the page's are; nothing drawn while the window can't be seen.
class MovingPaper: Paper {
    private static let fps = 24.0
    private static let slot = 1.0 / 6, moment = 5
    private static let offset = 0x7fffffff                        // moving-paper.js's OFFSET
    private static let speed = 3.0, swing = 2.0, brighter = 0.92  // moving-paper.js's SPEED, SWING and BRIGHTER, lively
    private static let chance = 0.003                             // and its STATIC
    private static let chars = ["·", ":", "+", "×", "⠿", "∙", "⠂", "⠒"].map { c -> (CTLine, CGFloat, CGFloat) in
        let line = CTLineCreateWithAttributedString(NSAttributedString(string: c, attributes: [
            .font: Palette.font(11), NSAttributedString.Key(kCTForegroundColorFromContextAttributeName as String): true,
        ]))
        var ascent: CGFloat = 0, descent: CGFloat = 0
        let width = CGFloat(CTLineGetTypographicBounds(line, &ascent, &descent, nil))
        return (line, width, (ascent - descent) / 2)
    }

    private var timer: Timer?
    private let started = CACurrentMediaTime()
    private var last = CACurrentMediaTime(), clock = 0.0

    private var still: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    override init(frame: NSRect) {
        super.init(frame: frame)
        NSWorkspace.shared.notificationCenter.addObserver(
            self, selector: #selector(changed),
            name: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification, object: nil)
    }
    required init?(coder: NSCoder) { fatalError() }
    deinit { NSWorkspace.shared.notificationCenter.removeObserver(self) }

    override func viewDidMoveToWindow() { run() }
    @objc private func changed() { run(); needsDisplay = true }

    /// Ticking while motion isn't reduced, and drawing while the window can be seen.
    private func run() {
        timer?.invalidate()
        timer = nil
        guard !still else { return }
        let timer = Timer(timeInterval: 1 / Self.fps, repeats: true) { [weak self] _ in
            guard let self, self.window?.occlusionState.contains(.visible) == true else { return }
            self.needsDisplay = true
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    /// moving-paper.js's `hash`, in the same whole-number arithmetic: a steady pseudo-random number in [0, 1).
    static func hash(_ i: Int, _ j: Int, _ k: Int) -> Double {
        func u(_ v: Int) -> UInt32 { UInt32(truncatingIfNeeded: v) }
        var h = (u(i) &* 0x27d4eb2d) ^ (u(j) &* 0x165667b1) ^ (u(k) &* 0x9e3779b1)
        h = (h ^ (h >> 15)) &* 0x85ebca6b
        h = (h ^ (h >> 13)) &* 0xc2b2ae35
        return Double(h ^ (h >> 16)) / 4294967296
    }

    override func draw(_ dirtyRect: NSRect) {
        guard !still, let ctx = NSGraphicsContext.current?.cgContext,
              let dot = Palette.dot.usingColorSpace(.sRGB) else { return super.draw(dirtyRect) }
        Palette.paper.setFill()
        dirtyRect.fill()

        let now = CACurrentMediaTime()
        clock += min(0.25, now - last) * Self.speed            // (no leap after the window was hidden)
        last = now
        let elapsed = now - started
        let slot = Int(elapsed / Self.slot)

        let step = 16.0, size = 1.5
        let nx = Int(bounds.width / step) + 1, ny = Int(bounds.height / step) + 1
        let cols = (0..<nx).map { sin(0.009 * Double($0) * step + 0.33 * clock) }
        let rows = (0..<ny).map { sin(0.012 * Double($0) * step - 0.27 * clock) }
        let diagonals = (0..<(nx + ny)).map { sin(0.006 * Double($0 - ny) * step + 0.19 * clock + 1.3) }

        let base = Double(dot.alphaComponent)
        ctx.setFillColor(dot.withAlphaComponent(1).cgColor)
        ctx.textMatrix = CGAffineTransform(scaleX: 1, y: -1)    // the view is flipped: text the right way up
        for j in 0..<ny {
            let y = Double(j) * step
            for i in 0..<nx {
                let x = Double(i) * step
                let n = (cols[i] + rows[j] + diagonals[i - j + ny]) / 3
                let own = slot + Int(Self.hash(i, j, Self.offset) * Double(Self.moment))    // a dot's own start
                let moment = own / Self.moment, age = Double(own % Self.moment)
                if Self.hash(i, j, moment) < Self.chance * (1 + n) {
                    let (line, width, middle) = Self.chars[Int(Self.hash(i, j, ~slot) * Double(Self.chars.count))]
                    ctx.setAlpha(min(0.9, base * 3 * (1 - age / 6) * (1 + 0.5 * n)))
                    ctx.textPosition = CGPoint(x: x - width / 2, y: y + middle)
                    CTLineDraw(line, ctx)
                } else {
                    let alpha = base * (1 + (n > 0 ? Self.brighter : Self.swing) * n)
                    guard alpha > 0 else { continue }
                    ctx.setAlpha(min(0.9, alpha))
                    ctx.fill(CGRect(x: x - size / 2, y: y - size / 2, width: size, height: size))
                }
            }
        }
        ctx.setAlpha(1)
    }
}

/// A box on the paper, as the page draws its boxes: the panel's colour, inside an ink hairline.
final class Box: NSView {
    override func draw(_ dirtyRect: NSRect) {
        Palette.panel.setFill()
        bounds.fill()
        Palette.ink.setStroke()
        let line = NSBezierPath(rect: bounds.insetBy(dx: 0.5, dy: 0.5))
        line.lineWidth = 1
        line.stroke()
    }
    override func viewDidChangeEffectiveAppearance() { needsDisplay = true }
}

/// A button as the page draws its own (`Button` in ui.tsx): square, an ink hairline; the main one filled with ink.
final class FlatButton: NSButton {
    var primary = false

    convenience init(_ title: String, primary: Bool = false, target: AnyObject, action: Selector) {
        self.init(frame: .zero)
        self.title = title
        self.primary = primary
        self.target = target
        self.action = action
        isBordered = false
        font = Palette.font(12, .medium)
        setButtonType(.momentaryPushIn)
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 30).isActive = true
    }

    override var intrinsicContentSize: NSSize {
        NSSize(width: (title as NSString).size(withAttributes: [.font: font!]).width + 28, height: 30)
    }

    override func draw(_ dirtyRect: NSRect) {
        let fill = primary ? Palette.ink : Palette.panel
        (isHighlighted ? fill.blended(withFraction: 0.25, of: Palette.mute) ?? fill : fill).setFill()
        bounds.fill()
        Palette.ink.setStroke()
        let line = NSBezierPath(rect: bounds.insetBy(dx: 0.5, dy: 0.5))
        line.lineWidth = 1
        line.stroke()
        let text = NSAttributedString(string: title, attributes: [
            .font: font!, .foregroundColor: primary ? Palette.paper : Palette.ink,
        ])
        let size = text.size()
        text.draw(at: NSPoint(x: (bounds.width - size.width) / 2, y: (bounds.height - size.height) / 2))
    }

    override func viewDidChangeEffectiveAppearance() { needsDisplay = true }
}

/// The engine didn't start, or stopped: said in plain words, with the end of its log, "Try again" and "Show the
/// log".
final class FailureScreen: Paper {
    let heading: String
    let text: String

    init(heading: String, text: String, log: String, target: AnyObject, tryAgain: Selector, showLog: Selector) {
        self.heading = heading
        self.text = text
        super.init(frame: .zero)

        func label(_ s: String, _ font: NSFont, _ colour: NSColor) -> NSTextField {
            let l = NSTextField(wrappingLabelWithString: s)
            l.font = font
            l.textColor = colour
            l.isSelectable = true
            l.preferredMaxLayoutWidth = 560
            return l
        }
        let mark = MarkView()
        mark.translatesAutoresizingMaskIntoConstraints = false
        mark.widthAnchor.constraint(equalToConstant: 32).isActive = true
        mark.heightAnchor.constraint(equalToConstant: 32).isActive = true

        // The log's end, in a box of its own that scrolls.
        let logView = NSTextView()
        logView.string = log.isEmpty ? "(The engine wrote nothing to its log.)" : log
        logView.font = Palette.font(11)
        logView.textColor = Palette.ink2
        logView.backgroundColor = .clear
        logView.drawsBackground = false
        logView.isEditable = false
        logView.isSelectable = true
        logView.textContainerInset = NSSize(width: 8, height: 8)
        logView.isVerticallyResizable = true
        logView.autoresizingMask = [.width]
        logView.textContainer?.widthTracksTextView = true
        let scroll = NSScrollView()
        scroll.documentView = logView
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        scroll.borderType = .noBorder
        scroll.translatesAutoresizingMaskIntoConstraints = false
        let logBox = Box()
        logBox.translatesAutoresizingMaskIntoConstraints = false
        logBox.addSubview(scroll)
        NSLayoutConstraint.activate([
            scroll.leadingAnchor.constraint(equalTo: logBox.leadingAnchor, constant: 1),
            scroll.trailingAnchor.constraint(equalTo: logBox.trailingAnchor, constant: -1),
            scroll.topAnchor.constraint(equalTo: logBox.topAnchor, constant: 1),
            scroll.bottomAnchor.constraint(equalTo: logBox.bottomAnchor, constant: -1),
            logBox.widthAnchor.constraint(equalToConstant: 560),
            logBox.heightAnchor.constraint(equalToConstant: 220),
        ])
        logView.setAccessibilityLabel("The end of the engine's log")

        let again = FlatButton("Try again", primary: true, target: target, action: tryAgain)
        again.keyEquivalent = "\r"
        let show = FlatButton("Show the log", target: target, action: showLog)
        let buttons = NSStackView(views: [again, show])
        buttons.spacing = 10

        let column = NSStackView(views: [
            mark,
            label(heading, Palette.font(15, .bold), Palette.ink),
            label(text, Palette.font(12), Palette.ink2),
            label("The end of the engine's log:", Palette.font(11), Palette.mute),
            logBox,
            buttons,
        ])
        column.orientation = .vertical
        column.alignment = .leading
        column.spacing = 12
        column.setCustomSpacing(18, after: mark)
        column.setCustomSpacing(6, after: column.views[3])
        column.setCustomSpacing(18, after: logBox)
        column.translatesAutoresizingMaskIntoConstraints = false
        addSubview(column)
        NSLayoutConstraint.activate([
            column.centerXAnchor.constraint(equalTo: centerXAnchor),
            column.centerYAnchor.constraint(equalTo: centerYAnchor, constant: 19),
        ])
    }
    required init?(coder: NSCoder) { fatalError() }
}
