// Where the app is running from (Applications.swift, issue vinylrip#135): which places ask to be moved into Applications, and
// in what words. mac/check.sh sees the sheet itself, on a launch pretending to be in two of them.

import Testing
@testable import Leadertape

private let home = "/Users/kim"

private func placed(_ path: String, readOnly: Bool = false, from original: String? = nil,
                    originalReadOnly: Bool = false) -> Placement {
    Placement.of(path: path, readOnly: readOnly, original: original, originalReadOnly: originalReadOnly, home: home)
}

private let hidden = "/private/var/folders/8x/abc123/T/AppTranslocation/5E2B4C1A-0F3D-4E7B-9A61-2C8D7F0B1E44/d/Leadertape.app"

@Test func whereItCanBeUpdatedNothingIsAsked() {
    #expect(placed("/Applications/Leadertape.app") == .fine)
    #expect(placed("/Users/kim/Applications/Leadertape.app") == .fine)
    #expect(placed("/Users/kim/dev/leadertape/dist/Leadertape.app") == .fine)              // a build in dist/
    #expect(placed("/Users/kim/dev/leadertape/worktrees/x/dist/Leadertape.app") == .fine)
    #expect(placed("/Users/kim/Downloads/Leadertape.app") == .fine)     // not hidden by macOS: it can be updated there
    #expect(placed("/Volumes/Records/Leadertape.app") == .fine)          // a disk of the person's own, written to
    #expect(Placement.fine.words == nil)
}

@Test func aHiddenCopyOfDownloads() {
    let p = placed(hidden, readOnly: true, from: "/Users/kim/Downloads/Leadertape.app")
    #expect(p == .hiddenCopy(from: "Downloads"))
    #expect(p.words?.heading == "Move Leadertape into Applications")
    #expect(p.words?.text == "Opened in Downloads, it's run by macOS from a hidden copy that can't be updated. "
        + "Quit, drag Leadertape into Applications and open it from there.")
    #expect(placed(hidden, from: "/Users/kim/Downloads/Leadertape 1.0/Leadertape.app")
        == .hiddenCopy(from: "Downloads › Leadertape 1.0"))
    #expect(placed(hidden, from: "/Users/kim/Leadertape.app") == .hiddenCopy(from: "Home"))
    #expect(placed(hidden, from: "/Users/Shared/Leadertape.app") == .hiddenCopy(from: "Users › Shared"))
}

@Test func aHiddenCopyFromWhereMacOSDoesntSay() {
    let p = placed(hidden, readOnly: true)
    #expect(p == .hiddenCopy(from: nil))
    #expect(p.words?.text == "Opened where it was downloaded, it's run by macOS from a hidden copy that can't be "
        + "updated. Quit, drag Leadertape into Applications and open it from there.")
    // Anywhere under /AppTranslocation/ is one, whatever the volume says.
    #expect(placed("/private/var/folders/T/AppTranslocation/X/d/Leadertape.app") == .hiddenCopy(from: nil))
}

@Test func theDiskImage() {
    // Opened on it: the disk image is a read-only volume.
    let p = placed("/Volumes/Leadertape/Leadertape.app", readOnly: true)
    #expect(p == .diskImage)
    #expect(p.words?.heading == "Move Leadertape into Applications")
    #expect(p.words?.text == "It's running from the disk image, where it can't be updated. "
        + "Quit, drag Leadertape into Applications and open it from there.")
    // A downloaded disk image is quarantined, so what's on it is hidden by macOS too: still the disk image.
    #expect(placed(hidden, readOnly: true, from: "/Volumes/Leadertape/Leadertape.app", originalReadOnly: true)
        == .diskImage)
    // Any read-only volume, wherever it's mounted.
    #expect(placed("/private/tmp/check/volume/Leadertape.app", readOnly: true) == .diskImage)
}

@Test func foldersAsThePageWritesThem() {
    #expect(folderText("/Users/kim/Downloads", home: home) == "Downloads")
    #expect(folderText("/Users/kim/Downloads/", home: "/Users/kim/") == "Downloads")
    #expect(folderText("/Users/kim", home: home) == "Home")
    #expect(folderText("/Volumes/Records/Apps", home: home) == "Records › Apps")
    #expect(folderText("/Users/kimberly/Desktop", home: home) == "Users › kimberly › Desktop")    // not the home folder
    #expect(folderText("/", home: home) == "/")
}
