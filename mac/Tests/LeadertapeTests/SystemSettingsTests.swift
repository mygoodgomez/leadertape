// System Settings opened where the engine's table says for this Mac's macOS (issue vinylrip#148): what the shell makes of the
// places the engine's ready line gives it.

import Foundation
import Testing
@testable import Leadertape

/// As the engine's ready line has them (server/shell.py), for macOS 27.
private let places: [String: Any] = [
    "microphone": ["words": "System Settings › Privacy & Security › Microphone", "pane": "Privacy & Security › Microphone",
                   "address": "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"],
    "files_and_folders": ["words": "System Settings › Privacy & Security › Files & Folders",
                          "pane": "Privacy & Security › Files & Folders",
                          "address": "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders"],
    "notifications": ["words": "System Settings › Notifications", "pane": "Notifications",
                      "address": "x-apple.systempreferences:com.apple.Notifications-Settings.extension?id={bundle_id}"],
]

@Test func eachPlaceOpensAtTheAddressTheEngineGave() {
    #expect(settingsAddress("microphone", in: places, app: "app.leadertape").absoluteString ==
            "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone")
    #expect(settingsAddress("files_and_folders", in: places, app: "app.leadertape").absoluteString ==
            "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders")
}

@Test func notificationsOpenAtThisAppsOwn() {
    #expect(settingsAddress("notifications", in: places, app: "app.leadertape").absoluteString ==
            "x-apple.systempreferences:com.apple.Notifications-Settings.extension?id=app.leadertape")
}

@Test func withNoAddressSystemSettingsOpensItself() {
    var none = places
    none["microphone"] = ["words": "System Settings › Privacy & Security › Microphone", "pane": "…", "address": NSNull()]
    #expect(settingsAddress("microphone", in: none, app: "app.leadertape") == systemSettingsApp)
    #expect(settingsAddress("somewhere_new", in: places, app: "app.leadertape") == systemSettingsApp)
    #expect(settingsAddress("microphone", in: nil, app: "app.leadertape") == systemSettingsApp)       // not ready yet
    #expect(systemSettingsApp.path == "/System/Applications/System Settings.app")
}

@Test func onlySystemSettingsAddressesAreOpened() {
    let elsewhere: [String: Any] = ["microphone": ["address": "https://example.com/"]]
    #expect(settingsAddress("microphone", in: elsewhere, app: "app.leadertape") == systemSettingsApp)
}

@Test func theEngineIsGivenThisMacsMacOS() {
    let v = ProcessInfo.processInfo.operatingSystemVersion
    #expect(macOSVersion == "\(v.majorVersion).\(v.minorVersion).\(v.patchVersion)")
    #expect(v.majorVersion >= 14)
}
