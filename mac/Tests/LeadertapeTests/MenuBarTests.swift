// The menu bar item (MenuBar.swift, docs/mac-app.md, “The menu bar item”): what it shows, from the lines of
// /api/record/events as the engine sends them. mac/check.sh sees the item follow a real recording.

import Foundation
import Testing
@testable import Leadertape

/// A status line of the stream, as the engine sends it (RecordStatus, trimmed to what the item reads).
private func status(_ phase: String, seconds: Double, line: String?, channels: Int? = 2, rip: String? = "r1") -> [String: Any] {
    ["phase": phase, "seconds": seconds, "status_line": line ?? NSNull(), "channels": channels ?? NSNull(),
     "job": rip ?? NSNull(), "mode": "record"]
}

@Test func theTimeIsThePagesClock() {
    #expect(TakeShown.clock(0) == "00:00")
    #expect(TakeShown.clock(462) == "07:42")
    #expect(TakeShown.clock(599.4) == "09:59")
    #expect(TakeShown.clock(59.5) == "01:00")            // rounded, as the page's
    #expect(TakeShown.clock(1234) == "20:34")
    #expect(TakeShown.clock(3723) == "1:02:03")
    #expect(TakeShown.clock(-1) == "00:00")
}

@Test func aRecordingAsTheStreamSaysIt() {
    var take = TakeShown()
    #expect(!take.heard)
    take.take("snapshot", status("recording", seconds: 61.6, line: "Waiting for the needle"))
    #expect(take.heard && take.title == "● 01:02" && take.statusLine == "Waiting for the needle")
    #expect(take.canStop && take.rip == "r1" && take.labels == ["L", "R"])
    #expect(take.bars == [0, 0])                                     // no meters yet

    // The meters: each channel's loudest frame, on the page's scale (−60 to 0 dBFS).
    take.take("meter", ["peaks": [[-30.0, -12.0], [-24.0, -15.0]], "clip": [false, false]])
    #expect(take.levels == [-24, -12] && take.meters == 1)
    #expect(take.bars == [0.6, 0.8])
    take.take("meter", ["peaks": [[-80.0, 3.0]], "clip": [false, true]])
    #expect(take.bars == [0, 1] && take.meters == 2)

    take.take("messages", ["messages": [], "state": "playing", "status_line": "Playing"])
    #expect(take.statusLine == "Playing")
    take.take("status", status("recording", seconds: 62.4, line: "Playing"))
    #expect(take.title == "● 01:02")

    // “Stop”: no Stop to press, and the meters empty, while it stops and is saved.
    take.take("status", status("stopping", seconds: 63, line: "Stopping"))
    #expect(!take.canStop && take.bars == [0, 0] && take.statusLine == "Stopping")
    take.take("status", status("saving", seconds: 63.2, line: "Saving the recording"))
    #expect(take.title == "● 01:03" && take.statusLine == "Saving the recording")
}

@Test func oneChannel() {
    var take = TakeShown()
    take.take("snapshot", status("recording", seconds: 1, line: "Starting", channels: 1))
    take.take("meter", ["peaks": [[-6.0], [-9.0]], "clip": [false]])
    #expect(take.labels == ["M"] && take.bars == [0.9])
}

@Test func aNewTakeStartsWithEmptyMeters() {
    var take = TakeShown()
    take.take("snapshot", status("recording", seconds: 30, line: "Playing"))
    take.take("meter", ["peaks": [[-6.0, -6.0]], "clip": [false, false]])
    take.take("status", status("starting", seconds: 0, line: "Starting", channels: nil, rip: nil))
    #expect(take.levels.isEmpty && take.channels == 2 && take.rip == nil && take.title == "● 00:00")
}

@Test func theStreamInPieces() {
    var stream = EventStream()
    let text = "event: snapshot\ndata: {\"phase\": \"recording\", \"seconds\": 2}\n\nevent: meter\r\ndata: {\"peaks\": [[-1, -2]]}\r\n\r\n"
    let bytes = Array(text.utf8)
    var events: [(String, [String: Any])] = []
    for at in stride(from: 0, to: bytes.count, by: 7) {               // as the network hands it over
        events += stream.feed(Data(bytes[at..<min(at + 7, bytes.count)]))
    }
    #expect(events.map(\.0) == ["snapshot", "meter"])
    #expect((events[0].1["seconds"] as? NSNumber)?.doubleValue == 2)
    #expect(stream.feed(Data("data: not json\n\n: a comment\n\n".utf8)).isEmpty)
}
