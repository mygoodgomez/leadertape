// The engine's output made into lines (Engine.swift): each start of it has its own buffer, so what one start left
// unfinished never runs into the next one's first line (issue vinylrip#183).

import Foundation
import Testing
@testable import Leadertape

@Test func aLineCutAcrossReadsIsGivenWhole() {
    let lines = Lines()
    #expect(lines.add(Data(#"{"t": "rea"#.utf8)).isEmpty)
    #expect(lines.add(Data("dy\"}\n{\"t\": \"activity\"}\n{\"t\"".utf8)) ==
            [Data(#"{"t": "ready"}"#.utf8), Data(#"{"t": "activity"}"#.utf8)])
    #expect(lines.add(Data(": \"notify\"}\n".utf8)) == [Data(#"{"t": "notify"}"#.utf8)])
}

@Test func eachStartsLinesAreItsOwn() {
    let last = Lines(), next = Lines()
    #expect(last.add(Data(#"{"t": "activity", "bu"#.utf8)).isEmpty)       // the last start, cut short
    #expect(next.add(Data("{\"t\": \"ready\", \"port\": 8766}\n".utf8)) == [Data(#"{"t": "ready", "port": 8766}"#.utf8)])
}
