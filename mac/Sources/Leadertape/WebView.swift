// The web view the page is shown in.

import AppKit
import WebKit

final class WebView: WKWebView {
    /// Where the page's title bar is, and the things to click in it, in CSS pixels from the top left: the page says,
    /// whenever they may have moved (`titleBar`, web/src/host.ts).
    var titleBar: (height: CGFloat, holes: [NSRect]) = (0, [])
    /// The files of the last drop on the page, and when: a drop gives the page their bytes, not their paths, so the
    /// page asks for these (`dropped`, Finder.swift) to use a recording where it is (B6).
    var dropped: (at: Date, files: [URL]) = (.distantPast, [])

    /// A drop: let through to the page, as anything dropped is, its files' paths kept first.
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let files = sender.draggingPasteboard.readObjects(forClasses: [NSURL.self],
                                                          options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        if !files.isEmpty { dropped = (Date(), files) }
        return super.performDragOperation(sender)
    }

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
/// it's in the app, with the app's version, its switches and whether it may record as they are now, the engine's token
/// (which the engine leaves out of the page: issue vinylrip#141), and `post` for the page's messages.
func pageScript(switches: [String: Bool], microphone: String, token: String) -> String {
    let host: [String: Any] = ["version": appVersion, "switches": switches, "microphone": microphone, "token": token]
    let json = String(decoding: try! JSONSerialization.data(withJSONObject: host, options: [.sortedKeys]), as: UTF8.self)
    return """
        window.leadertapeHost = Object.assign(\(json), {
          post: (message) => window.webkit.messageHandlers.leadertape.postMessage(message),
        });
        """
}

/// The engine's token as a cookie, put in the web view's cookies before the page loads (issue vinylrip#141). The engine asks
/// every request for the token, the page's own included; the page sends it as a header with what it sends itself
/// (`window.leadertapeHost.token`), and this carries it with what it can't add a header to: <audio> elements, event
/// streams, images, downloads, the page itself. For 127.0.0.1 alone (no Domain: an address has no other hosts), any
/// port (a cookie has none: the engine's may change on "Try again"), every path. HttpOnly, so the page's scripts can't
/// read it (the page has the token from the shell anyway). SameSite=Strict, so it goes only with the page's own
/// requests, never with one from another site. Not Secure: the engine is plain http on the loopback. No Expires, so
/// it's kept only while the app runs: the token is a new one each launch.
func tokenCookie(_ token: String) -> HTTPCookie? {
    HTTPCookie.cookies(withResponseHeaderFields: ["Set-Cookie": "\(tokenCookieName)=\(token); Path=/; HttpOnly; SameSite=Strict"],
                       for: URL(string: "http://127.0.0.1/")!).first
}

/// The cookie's name: the engine's TOKEN_COOKIE (src/leadertape/server/app.py).
let tokenCookieName = "leadertape_token"
