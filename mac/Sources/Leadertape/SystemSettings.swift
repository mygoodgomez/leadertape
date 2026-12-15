// System Settings, opened where it should be on this Mac's macOS (issue vinylrip#148). Apple renames and moves its panes
// between versions, and the addresses that open them aren't documented, so they're in one table, the engine's
// (src/leadertape/system_settings.json): the shell gives the engine the Mac's macOS (LEADERTAPE_MACOS), and the engine's
// ready line gives back, for that macOS, each place's words and address (Engine.swift, `settingsPlaces`). The page
// has the same words from the engine. Where the table knows no address for a place, System Settings opens by itself,
// and the words around the button say where to go.

import AppKit

/// This Mac's macOS, as "27.2.1": given to the engine, which goes by it for System Settings' words and addresses.
let macOSVersion: String = {
    let v = ProcessInfo.processInfo.operatingSystemVersion
    return "\(v.majorVersion).\(v.minorVersion).\(v.patchVersion)"
}()

/// System Settings itself, for a place with no address.
let systemSettingsApp = URL(fileURLWithPath: "/System/Applications/System Settings.app")

/// What opens System Settings at `place` (`microphone`, `files_and_folders`, `notifications`): its address in the
/// engine's `places`, with `{bundle_id}` this app's; or System Settings itself, where there's none (or it isn't one
/// of System Settings' addresses).
func settingsAddress(_ place: String, in places: [String: Any]?, app: String) -> URL {
    guard let address = (places?[place] as? [String: Any])?["address"] as? String,
          address.hasPrefix("x-apple.systempreferences:"),
          let url = URL(string: address.replacingOccurrences(of: "{bundle_id}", with: app)) else { return systemSettingsApp }
    return url
}

/// What a check (mac/check.sh) would have had opened, in order: the info file's `settings_opened`.
var settingsOpened: [String] = []

extension AppDelegate {
    /// System Settings, at `place` as the engine's table has it for this Mac's macOS. A check opens nothing: it's in
    /// the info file.
    func openSystemSettings(_ place: String) {
        let url = settingsAddress(place, in: engine.settingsPlaces, app: Bundle.main.bundleIdentifier ?? "app.leadertape")
        guard !keepsNothing else {
            settingsOpened.append(url.absoluteString)
            note("System Settings not opened (a check): \(url.absoluteString)")
            return writeInfo()
        }
        note("System Settings opened, for \(place): \(url.absoluteString)")
        NSWorkspace.shared.open(url)
    }
}
