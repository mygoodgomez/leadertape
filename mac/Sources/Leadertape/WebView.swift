// The web view the page is shown in.

import AppKit
import WebKit

final class WebView: WKWebView {
    /// Where the page's title bar is, and the things to click in it, in CSS pixels from the top left: the page says,
    /// whenever they may have moved (`titleBar`, web/src/host.ts).
    var titleBar: (height: CGFloat, holes: [NSRect]) = (0, [])

    /// A press in the page's title bar, outside everything in it to click, moves the window, and a double-click there
    /// zooms it as the Mac's setting says (B0's fifth answer): decided here, as the mouse goes down, since a message
    /// from the page would come once the press is over.
    override func mouseDown(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        let points = NSPoint(x: p.x, y: isFlipped ? p.y : bounds.height - p.y)          // from the top, as the page
        let at = NSPoint(x: points.x / pageZoom, y: points.y / pageZoom)                   // and in its pixels
        guard at.y < titleBar.height, !titleBar.holes.contains(where: { $0.contains(at) }), let window else {
            return super.mouseDown(with: event)
        }
        if event.clickCount == 2 {
            switch UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") {
            case "Minimize": window.performMiniaturize(nil)
            case "None": break
            default: window.performZoom(nil)
            }
        } else {
            window.performDrag(with: event)
        }
    }

    /// The right-click menu, without going back or forward or loading the page again, but in a debug build.
    override func willOpenMenu(_ menu: NSMenu, with event: NSEvent) {
        #if !DEBUG
        let away = ["WKMenuItemIdentifierReload", "WKMenuItemIdentifierGoBack", "WKMenuItemIdentifierGoForward"]
        for item in menu.items where away.contains(item.identifier?.rawValue ?? "") { menu.removeItem(item) }
        while menu.items.first?.isSeparatorItem == true { menu.removeItem(at: 0) }
        while menu.items.last?.isSeparatorItem == true { menu.removeItem(at: menu.items.count - 1) }
        #endif
        super.willOpenMenu(menu, with: event)
    }
}

/// What the shell puts in the page before it loads: `window.leadertapeHost` (web/src/host.ts), so the page knows
/// it's in the app, with the app's version, its switches, whether it may record and whether it opens at login as they
/// are now, and `post` for the page's messages.
func pageScript(switches: [String: Bool], microphone: String, loginItem: String) -> String {
    let host: [String: Any] = ["version": appVersion, "switches": switches, "microphone": microphone, "loginItem": loginItem]
    let json = String(decoding: try! JSONSerialization.data(withJSONObject: host, options: [.sortedKeys]), as: UTF8.self)
    return """
        window.leadertapeHost = Object.assign(\(json), {
          post: (message) => window.webkit.messageHandlers.leadertape.postMessage(message),
        });
        """
}
