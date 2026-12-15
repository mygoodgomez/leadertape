// The menus (docs/mac-app.md, “The shell”). Each item is either one of AppKit's own or sends the page one of the
// bridge's events (web/src/host.ts): none does anything to a rip itself. Those that go to the page wait for it.

import AppKit

/// The page's zoom steps, as a browser's.
let zooms: [CGFloat] = [0.5, 0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2]

extension AppDelegate {
    func makeMenus() {
        let main = NSMenu()
        @discardableResult
        func menu(_ title: String, _ items: [NSMenuItem]) -> NSMenu {
            let item = NSMenuItem()
            let m = NSMenu(title: title)
            items.forEach(m.addItem)
            item.submenu = m
            main.addItem(item)
            return m
        }
        /// One of AppKit's own (`target` nil: whoever in the window takes it), or the shell's (`mine`).
        func item(_ title: String, _ action: Selector, _ key: String = "", _ modifiers: NSEvent.ModifierFlags = .command,
                  mine: Bool = false) -> NSMenuItem {
            let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
            i.keyEquivalentModifierMask = modifiers
            if mine { i.target = self }
            return i
        }
        /// An item that sends the page an event.
        func page(_ title: String, _ event: String, _ detail: [String: Any] = [:], _ key: String = "",
                  _ modifiers: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = item(title, #selector(toPage(_:)), key, modifiers, mine: true)
            i.representedObject = PageEvent(name: event, detail: detail)
            return i
        }
        func go(_ title: String, _ hash: String, _ key: String = "", _ modifiers: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            page(title, "navigate", ["hash": hash], key, modifiers)
        }

        menu("Leadertape", [
            item("About Leadertape", #selector(showAbout), mine: true),
            item("Check for Updates…", #selector(checkForUpdates), mine: true),
            .separator(),
            go("Settings…", "#/settings", ","),
            .separator(),
            item("Hide Leadertape", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            item("Show All", #selector(NSApplication.unhideAllApplications(_:))),
            .separator(),
            item("Quit Leadertape", #selector(NSApplication.terminate(_:)), "q"),
        ])
        menu("File", [
            go("New Rip", "#/", "n"),
            item("Open Recording…", #selector(openRecording(_:)), "o", mine: true),       // (Finder.swift)
            .separator(),
            page("Show in Finder", "showInFinder", [:], "r", [.command, .shift]),
            .separator(),
            item("Close Window", #selector(NSWindow.performClose(_:)), "w"),
        ])
        // Cut, Copy, Paste and Select All are AppKit's own: without them, ⌘C and ⌘V do nothing in a web view. Undo is
        // the page's: in a text field the field's own undo, on Review the review's. (Review takes ⌘Z itself first,
        // so this only comes when the page didn't.)
        menu("Edit", [
            page("Undo", "undo", [:], "z"),
            item("Redo", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
        ])
        let bigger = item("Zoom In", #selector(zoomIn), "+", mine: true)
        let biggerToo = item("Zoom In", #selector(zoomIn), "=", mine: true)      // ⌘= too, as in Safari, unseen
        biggerToo.isHidden = true
        biggerToo.allowsKeyEquivalentWhenHidden = true
        menu("View", [
            page("Toggle Sidebar", "toggleSidebar", [:], "s", [.command, .control]),
            .separator(),
            go("Rips", "#/rips"),
            go("To Review", "#/rips/review"),
            .separator(),
            item("Actual Size", #selector(actualSize), "0", mine: true),
            bigger,
            biggerToo,
            item("Zoom Out", #selector(zoomOut), "-", mine: true),
            .separator(),
            item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]),
        ])
        let windows = menu("Window", [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:))),
            .separator(),
            item("Leadertape", #selector(showWindow), "", mine: true),
        ])
        let help = menu("Help", [page("Keyboard Shortcuts", "shortcuts")])
        NSApp.mainMenu = main
        NSApp.windowsMenu = windows
        NSApp.helpMenu = help
    }

    @objc func toPage(_ sender: NSMenuItem) {
        guard let event = sender.representedObject as? PageEvent else { return }
        window.makeKeyAndOrderFront(nil)
        send(event.name, event.detail)
    }

    @objc func showWindow() { window.makeKeyAndOrderFront(nil) }

    @objc func checkForUpdates() { updates.check() }          // (Updates.swift)

    @objc func actualSize() { zoom(to: 1) }
    @objc func zoomIn() { zoom(to: zooms.first { $0 > web.pageZoom + 0.001 } ?? web.pageZoom) }
    @objc func zoomOut() { zoom(to: zooms.last { $0 < web.pageZoom - 0.001 } ?? web.pageZoom) }

    /// The page's zoom, remembered.
    func zoom(to z: CGFloat) {
        web.pageZoom = z
        Kept["PageZoom"] = Double(z)
    }

    /// What can be chosen now: what goes to the page only once it's there, and Show in Finder only while the page
    /// says so (`menus`: while the success screen is up).
    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if let event = item.representedObject as? PageEvent {
            return screen == "page" && (event.name != "showInFinder" || menuState["showInFinder"] == true)
        }
        switch item.action {
        case #selector(checkForUpdates): return updates.canCheck
        case #selector(actualSize): return screen == "page" && web.pageZoom != 1
        case #selector(zoomIn): return screen == "page" && web.pageZoom < zooms.last!
        case #selector(zoomOut): return screen == "page" && web.pageZoom > zooms.first!
        default: return true
        }
    }
}

/// A menu item's event for the page.
final class PageEvent: NSObject {
    let name: String
    let detail: [String: Any]
    init(name: String, detail: [String: Any]) {
        self.name = name
        self.detail = detail
    }
}
