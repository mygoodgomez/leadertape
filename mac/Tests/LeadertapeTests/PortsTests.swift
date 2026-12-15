// The ports the shell asks the engine for (Engine.swift): each user account on the Mac starts at its own (issue vinylrip#140).

import Foundation
import Testing
@testable import Leadertape

@Test func theFirstAccountStartsAt8766() {
    #expect(portsToTry(uid: 501) == Array(8766...8775))
}

@Test func eachAccountStartsAtItsOwnAndGoesRound() {
    #expect(portsToTry(uid: 502) == Array(8767...8775) + [8766])
    #expect(portsToTry(uid: 511).first == 8766)          // ten accounts on, round again
    #expect(portsToTry(uid: 0).first == 8775)            // root, or any uid under 501: still one of the ten
    for uid: uid_t in [0, 80, 499, 501, 502, 503, 510, 511, 1000, 4_294_967_294] {
        #expect(Set(portsToTry(uid: uid)) == Set(8766...8775), "uid \(uid)")
    }
}
