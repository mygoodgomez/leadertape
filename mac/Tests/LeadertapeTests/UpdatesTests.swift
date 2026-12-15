// Updates (Updates.swift, docs/releasing.md “Updates”): an update waits while the engine says something runs, and the
// switch "Check for updates automatically" and Sparkle's own setting stay the same. mac/check.sh sees both in a real
// update.

import Testing
@testable import Leadertape

@Test func withNothingRunningAnUpdateIsShownAndInstalledAtOnce() {
    let wait = UpdateWait()
    var shown = 0
    wait.show = { shown += 1 }
    #expect(wait.showsFound(userInitiated: false))
    #expect(wait.showsFound(userInitiated: true))
    var installed = false
    #expect(!wait.waits { installed = true })          // not postponed: Sparkle goes ahead itself
    #expect(!installed && !wait.installWaits)
    wait.engine(nil)
    #expect(shown == 0 && !installed)
}

@Test func anUpdateFoundByItselfWhileRecordingWaitsUntilTheRecordingIsSaved() {
    let wait = UpdateWait()
    var shown = 0
    wait.show = { shown += 1 }
    wait.engine("Recording")
    #expect(!wait.showsFound(userInitiated: false))     // nothing shown
    wait.hold()
    #expect(wait.held)
    wait.engine("Recording")                            // (said again, as the engine's progress lines do)
    #expect(shown == 0)
    wait.engine("ID'ing tracks")                        // one thing after another: still waiting
    #expect(shown == 0 && wait.held)
    wait.engine(nil)
    #expect(shown == 1 && !wait.held)
    wait.engine(nil)
    #expect(shown == 1)                                 // once
}

@Test func checkingForUpdatesByHandShowsItEvenWhileRecording() {
    let wait = UpdateWait()
    wait.engine("Recording")
    #expect(wait.showsFound(userInitiated: true))
}

@Test func anUpdateHeldAndThenSeenIsNotShownAgain() {
    let wait = UpdateWait()
    var shown = 0
    wait.show = { shown += 1 }
    wait.engine("Making files")
    wait.hold()
    wait.seen()                                         // brought forward by Check for Updates… meanwhile
    wait.engine(nil)
    #expect(shown == 0)
}

@Test func installingWhileSomethingRunsWaitsThenGoesOnce() {
    let wait = UpdateWait()
    var installed = 0, shown = 0
    wait.show = { shown += 1 }
    wait.engine("Recording")
    #expect(wait.waits { installed += 1 })              // postponed
    #expect(wait.installWaits && installed == 0)
    wait.engine("Recording")
    #expect(installed == 0)
    wait.engine(nil)
    #expect(installed == 1 && !wait.installWaits && shown == 0)
    wait.engine(nil)
    #expect(installed == 1)
}

@Test func aWaitingInstallGoesAtOnceWhenTheEngineSaysNothingRunsAfterAll() {
    let wait = UpdateWait()
    var installed = 0
    wait.engine("ID'ing tracks")
    #expect(wait.waits { installed += 1 })
    wait.goNow()                                        // /api/activity, asked, has no question: over meanwhile
    #expect(installed == 1 && !wait.installWaits)
    wait.engine(nil)
    #expect(installed == 1)
}

@Test func theWaitingWords() {
    let words = waitingWords(heading: "A record is being recorded.", version: "0.2.0")
    #expect(words.heading == "A record is being recorded.")
    #expect(words.text == "The update to Leadertape 0.2.0 waits until that's finished. Then it's installed, and "
        + "Leadertape opens again.")
}

/// A pretend switch and Sparkle setting, each telling the other as the app's do.
private final class Both {
    var chosen: Bool?
    var sparkle: Bool?                      // nil: never set (Sparkle asks, at the second launch)
    var switchedBySparkle: [Bool] = []
    lazy var sync: UpdateSwitch = UpdateSwitch(
        chosen: { self.chosen },
        setSwitch: { on in
            self.switchedBySparkle.append(on)
            self.chosen = on
            self.sync.switched(on)          // as appSwitches' observer does
        },
        setSparkle: { on in
            guard self.sparkle != on else { return }
            self.sparkle = on
            self.sync.sparkleSaid(on)       // as the KVO observer does
        })
}

@Test func neverSwitchedSparkleIsLeftToAskOnce() {
    let both = Both()
    both.sync.launched()
    #expect(both.sparkle == nil)
}

@Test func switchedBeforeSparkleFollowsFromLaunchAndNeverAsks() {
    for on in [true, false] {
        let both = Both()
        both.chosen = on
        both.sync.launched()
        #expect(both.sparkle == on)
        #expect(both.switchedBySparkle.isEmpty)
    }
}

@Test func switchedInSettingsSparkleFollowsBothWays() {
    let both = Both()
    both.chosen = true
    both.sync.launched()
    both.chosen = false
    both.sync.switched(false)
    #expect(both.sparkle == false && both.switchedBySparkle.isEmpty)
    both.chosen = true
    both.sync.switched(true)
    #expect(both.sparkle == true && both.switchedBySparkle.isEmpty)
}

@Test func sparklesQuestionAnsweredSetsTheSwitch() {
    for on in [true, false] {
        let both = Both()
        both.sync.launched()
        both.sparkle = on                   // the person answered Sparkle's question
        both.sync.sparkleSaid(on)
        #expect(both.chosen == on)
        #expect(both.switchedBySparkle == [on])
    }
}

@Test func aSwitchSetByTheShellIsAnEventForThePage() {
    // Sparkle's question answered sets the switch from the shell, which tells the page (web/src/host.ts, `appSwitch`).
    for on in [true, false] {
        let event = switchedEvent(.checkForUpdates, on)
        #expect(event["switch"] as? String == "check_for_updates")
        #expect(event["on"] as? Bool == on)
    }
}
