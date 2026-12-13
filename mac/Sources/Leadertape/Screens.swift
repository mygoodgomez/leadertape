// What the window shows when it isn't showing the page: the launch screen, while the engine starts, and the screen
// for an engine that didn't start or stopped. Both in the page's own look (web/src/index.css): the dotted paper,
// the mark, ink hairlines, square corners, one monospaced face.

import AppKit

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

    override func draw(_ dirtyRect: NSRect) {
        let u = bounds.width / 16
        Palette.ink.setFill()
        for (x, y, w, h) in Self.ink { NSRect(x: x * u, y: y * u, width: w * u, height: h * u).fill() }
        Palette.accent.setFill()
        NSRect(x: 6 * u, y: 6 * u, width: 2 * u, height: 4 * u).fill()
    }

    override func viewDidChangeEffectiveAppearance() { needsDisplay = true }
}

/// Shown from the moment the window opens until the page says it has drawn (`ready`), so there's no blank window
/// while Python starts.
final class LaunchScreen: Paper {
    override init(frame: NSRect) {
        super.init(frame: frame)
        let mark = MarkView()
        mark.translatesAutoresizingMaskIntoConstraints = false
        addSubview(mark)
        NSLayoutConstraint.activate([
            mark.widthAnchor.constraint(equalToConstant: 64), mark.heightAnchor.constraint(equalToConstant: 64),
            mark.centerXAnchor.constraint(equalTo: centerXAnchor),
            mark.centerYAnchor.constraint(equalTo: centerYAnchor, constant: -19),     // the middle under the title bar
        ])
        setAccessibilityElement(true)
        setAccessibilityRole(.group)
        setAccessibilityLabel("Leadertape is starting")
    }
    required init?(coder: NSCoder) { fatalError() }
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
