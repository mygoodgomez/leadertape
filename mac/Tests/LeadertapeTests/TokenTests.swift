// The engine's token as a cookie in the web view (issue vinylrip#141). mac/check.sh sees the page load, play and stream with it,
// given the token in `window.leadertapeHost` too, and the engine refuse a request without it.

import Foundation
import Testing
@testable import Leadertape

private let token = "0123456789abcdef0123456789abcdef"

@Test func theCookieIsForTheEnginesAddressAloneAndOnlyWhileTheAppRuns() throws {
    let cookie = try #require(tokenCookie(token))
    #expect(cookie.name == "leadertape_token")         // the engine's TOKEN_COOKIE
    #expect(cookie.value == token)
    #expect(cookie.domain == "127.0.0.1")              // that host alone: no leading dot
    #expect(cookie.path == "/")
    #expect(cookie.isHTTPOnly)
    #expect(cookie.sameSitePolicy == .sameSiteStrict)
    #expect(!cookie.isSecure)                         // the engine is plain http
    #expect(cookie.isSessionOnly)                     // a new token each launch: nothing kept
    #expect(cookie.portList ?? [] == [])              // any port: the engine's may change on "Try again"
}
