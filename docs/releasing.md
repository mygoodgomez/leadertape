# Releasing Leadertape

How a release of the Mac app is made, signed, published and updated, what it needs on the Mac that makes it, and
what has to be kept up. How the app itself is put together is in [mac-app.md](mac-app.md); the website and the update
feed's Worker are in [site/README.md](../site/README.md).

Contents: [what a release is](#what-a-release-is), [what the Mac needs, once](#what-the-mac-needs-once),
[the version and the build number](#the-version-and-the-build-number), [making a release](#making-a-release),
[the disk image](#the-disk-image), [checking a release by hand](#checking-a-release-by-hand),
[updates](#updates), [while developing](#while-developing),
[what can't change once a copy ships](#what-cant-change-once-a-copy-ships),
[what comes round every year](#what-comes-round-every-year),
[when it breaks in someone else's hands](#when-it-breaks-in-someone-elses-hands).


## What a release is

- **A version**, `MAJOR.MINOR.PATCH` in `pyproject.toml`, with an entry in `CHANGELOG.md`.
- **A tag**, `v<version>`, made by `mac/release.sh` once the disk image is notarised and checked.
- **A disk image**, `Leadertape-<version>.dmg`: signed with the Developer ID, notarised by Apple and stapled. It's the
  GitHub release of that tag, in the repo `mac/github-repo` names, so it's at
  `https://github.com/<repo>/releases/download/v<version>/Leadertape-<version>.dmg`.
- **The source of what's bundled under the GPL and the LGPL**, as the archives the app was built from, beside the disk
  image as files of the same GitHub release: ffmpeg's, LAME's, soxr's and dav1d's (pinned in `mac/build-ffmpeg.sh`),
  and mutagen's source archive (pinned in `mac/release.sh`), about 17 MB in all. Nothing of GCC's: the GCC runtime
  libraries scipy's wheel carries are left out of the app (mac-app.md, "The bundle"). The licences' `README.txt` in the
  app says they're there. Leadertape's own source is the tag.
- **An entry in the update feed**, `https://leadertape.app/appcast.xml`, which every copy checks once a day. The home
  page's Download, `https://leadertape.app/download`, goes to the newest entry's disk image.

The repo has to be public: the app bundles GPL code (mutagen), so its source must be there for whoever has a copy,
and a private repo's releases can't be downloaded. Decision: releases are made and signed on the developer Mac, so the
update key never goes to GitHub.


## What the Mac needs, once

**The Apple Developer Program** (99 US dollars a year), and in the login keychain a **"Developer ID Application"
certificate made from the G2 Sub-CA**:

1. **Ask for the certificate.** In Keychain Access: Keychain Access › Certificate Assistant › Request a Certificate From
   a Certificate Authority. Your email, a name (say "Leadertape Developer ID"), "Saved to disk". This makes the
   certificate's private key in the login keychain, and a `.certSigningRequest` file.
2. **Make it, from the G2 Sub-CA.** At developer.apple.com › Account › Certificates, IDs & Profiles › Certificates, the
   "+": "Developer ID Application", Continue. Choose **G2 Sub-CA** (Xcode 11.4.1 or later) as the Developer ID
   Certificate Authority: the "Previous Sub-CA" expires on 1 February 2027. Give it the `.certSigningRequest`, and
   download the certificate (a `.cer`).
3. **Put it in the keychain.** Double-click the `.cer`. If the next step doesn't list it, the G2 intermediate is missing:
   download "Developer ID - G2" from apple.com/certificateauthority and double-click it too. Then `security
   find-identity -v -p codesigning` lists `Developer ID Application: <name> (<team ID>)`: the identity's name.
4. **Keep a copy.** In Keychain Access, the certificate with its key, exported as a `.p12` with a password, kept
   somewhere other than this Mac.

**A notarisation profile.** At account.apple.com › Sign-In and Security › App-Specific Passwords, make one called
"notarytool" (changing the Apple Account's password revokes it: then make a new one and store it again). Then, with the
team ID from step 3:

```
xcrun notarytool store-credentials leadertape-notary --apple-id <Apple Account email> --team-id <team ID>
```

It asks for the app-specific password, checks it with Apple, and keeps it in the login keychain.

**Their names, for the scripts**, in `~/.zshrc`, never in the repo (the secrets stay in the keychain):

```
export LEADERTAPE_SIGN_IDENTITY="Developer ID Application: <name> (<team ID>)"
export LEADERTAPE_NOTARY_PROFILE=leadertape-notary
```

The first signed build asks whether `codesign` may use the key: “Always Allow”, with the Mac's password.

**The key updates are signed with** (Sparkle's EdDSA key). Made once, and never again: every copy handed out trusts
only this key's signature, for good. Its public half is in `mac/sparkle-public-key.txt` (every copy carries it, in
`Info.plist` as `SUPublicEDKey`), its private half in the login keychain, account "leadertape", and a copy in the
password manager, as a secure note named "Leadertape updates key (Sparkle EdDSA, account leadertape)".
- **Made** with `"$(mac/sparkle.sh)/bin/generate_keys" --account leadertape` (`mac/sparkle.sh` fetches Sparkle's tools,
  pinned, into `mac/.cache`, and prints where). Run again, it makes nothing new: it prints the same public half.
- **Backed up** with `generate_keys --account leadertape -x <file>`: the file holds the private key itself (one line
  of base64). Copy the line into the password manager, then delete the file and empty the Trash.
- **On a new Mac**, `generate_keys --account leadertape -f <a file with that line>` puts it back in the keychain.
- **What losing it means:** no copy already handed out could be updated again. Each trusts only an update signed with
  this key, in a feed signed with it too; a new key would only reach people who download Leadertape again by hand, and
  nothing in their copy would tell them to. (Sparkle's "key rotation" needs the old key too, for a signed feed: don't
  count on it.) **What leaking it means:** someone who also had the Developer ID, or the feed, could offer an update
  every copy takes. So it's never in the repo, never in a file left on disk, and never on GitHub.
- Without the public half in `mac/sparkle-public-key.txt`, builds use a throwaway key made in `mac/.cache` (as the
  tests do), and `mac/release.sh` refuses to make a release.

**The Discogs app key**, `src/leadertape/discogs-app.json` (git-ignored), or the file `LEADERTAPE_DISCOGS_APP` names. Its
key and secret are also at discogs.com/settings/developers. `mac/release.sh` refuses a release without it.

**`wrangler`, logged in** (`npx wrangler login`, in `site/`), to publish the feed and read the counts
(site/README.md).


## The version and the build number

The build number (`CFBundleVersion`) is made from the version alone by `mac/build-number.sh`: MAJOR × 10000 + MINOR ×
100 + PATCH, so 0.1.0 is 100, 0.1.1 is 101, 0.5.0 is 500 and 1.0.0 is 10000. About shows both: "Version 0.5.0 (500)".

- **Why from the version.** Sparkle offers an update only when its build number is higher than the copy's, so a number
  that ever went down would leave every copy out there without updates, and nothing would say so. A count of git's
  commits goes down when history is rewritten, in a shallow clone and on a branch. The version is the one thing a
  release has to raise anyway, so the number can't be forgotten, needs no commit of its own, and is the same in any
  copy of the tagged source.
- **The version must be MAJOR.MINOR.PATCH**, with MINOR and PATCH under 100, or the numbers would stop rising in the
  versions' order. Anything else (`0.1`, `0.100.0`, `0.2.0b1`) is refused before the build starts.
- **The version is raised in the release's own commit**, not ahead of it, so a build between releases has the last
  release's number: never newer than the next release.
- **A broken release is followed by a new patch version**, never published again under its own.
- `mac/build-number.sh check appcast.xml` (or `check <number>`) says whether this version's number is higher than the
  newest in a feed; `release.sh` runs it. `tests/test_build_number.py` holds the script to all of this.


## Making a release

From a checkout of `main`, with nothing uncommitted and the identities named:

1. **Raise the version** in `pyproject.toml`, and write its entry in `CHANGELOG.md` (a `## <version>` heading, then a
   few plain lines for the person updating, under `### New`, `### Improved` and `### Fixed`): it's what the update
   window shows as what's new. Commit both.
   Then run every test on that commit, those a pull request's checks left out too: the whole suite on this Mac
   (`LEADERTAPE_REQUIRE_E2E=1 .venv/bin/pytest -n 8`), and, for a clean machine, the checks on GitHub (Actions, Checks,
   Run workflow, on `main`). A run there whose jobs were only cancelled found no Mac free: it says nothing of the release.
2. **`mac/release.sh`**, with `LEADERTAPE_APPCAST=https://leadertape.app/appcast.xml` once there's a release in the feed
   (unset for the first, which starts a new feed). Its header says each step. Before building it refuses a version
   tagged before (here or on origin), a build number not higher than the feed's newest (or, without a feed, the newest
   tag's), changes not committed, and a release without the update key, the Discogs key or a `CHANGELOG.md` entry.
   It also refuses source pinned for a mutagen other than `mac/requirements.lock`'s. Then:
   - the source archives are fetched into `mac/.cache/src`, if they aren't there, and each is checked against its
     pinned hash (one that doesn't match is refused and deleted, so the next run fetches it again);
   - `mac/build.sh` builds and signs, without `check.sh`'s hooks (an app built with them is refused), and every program
     and library in the app is checked for the hardened runtime, a secure timestamp and the Developer ID;
   - the disk image is made, signed, sent to Apple (`notarytool submit --wait`, with Apple's log when it's refused;
     the account's first took about 30 minutes) and stapled;
   - it's checked as a download: a copy marked as a browser marks one, opened by Gatekeeper (`spctl -a -t open
     --context context:primary-signature`), mounted, and the app on it assessed (`spctl -a -vv`) and verified
     (`codesign --verify --deep --strict`);
   - the source archives are copied beside the disk image, and each is checked again there;
   - the update feed (`mac/appcast.py`): the disk image signed for Sparkle with the keychain's key, which must be the
     one the app was built with; its entry (title, date, `sparkle:version` = the build number,
     `sparkle:shortVersionString`, `sparkle:minimumSystemVersion` 14.0, what's new from `CHANGELOG.md` as Markdown, the
     download's address, length and signature) put first in a copy of the published feed; then the feed signed
     (`sign_update` embeds the signature at its end: an edit by hand breaks it) and both signatures checked. A
     published feed that isn't signed with the key, or whose newest build isn't lower, is refused, its signature
     checked before any of it is read. Written as `appcast.xml` beside the disk image, with what's new as
     `Leadertape-<version>-notes.md`, for the GitHub release's notes;
   - the tag `v<version>` is made.

   Nothing is published: it ends with the three commands that publish it (`mac/publish-steps.sh`), each a line that
   can be pasted into a shell as it is, from any folder, with every file named in full. Run them in this order:
3. **Push the tag:** `git -C <checkout> push origin v<version>`. (Made by mistake: `git tag -d v<version>`, before
   it's pushed.)
4. **The disk image, as the GitHub release, with the source archives:** `gh release create v<version> <dmg> <the
   archives> --repo <repo> --title "Leadertape <version>" --notes-file <the notes>`. Not as a pre-release, even for a
   beta: the README's download link is `releases/latest`, which skips pre-releases. Sponsors thanked with a release
   (GitHub Sponsors' one-time tier) go in the notes file first, as a last line: never in `CHANGELOG.md`.
5. **Then the feed:** `site/publish-feed.sh <dir>/appcast.xml` checks its signature, publishes it, and waits until
   leadertape.app serves exactly those bytes. Every copy that checks finds the release from then on. It also points
   the home page's Download (`https://leadertape.app/download`) at the feed's newest disk image, and waits until it
   goes there: so the download is the release the update check offers, from the same step.
6. **Afterwards**, `site/users.sh` shows the checks counted each day, by version: about how many copies are in use.

**Without the names**, `release.sh` makes `Leadertape-<version>-ad-hoc.dmg` (or `…-not-notarised.dmg`, with an identity
and no profile), checked the same way but for Gatekeeper's verdict, which is only said. It isn't tagged and gets no
feed entry, and ends: "NOT FOR HANDING OUT." The source archives go beside it all the same. `LEADERTAPE_RELEASE_DIR` puts the image somewhere other than `dist/`;
`LEADERTAPE_SPARKLE_KEY_FILE` signs with a key from a file instead of the keychain, for trying the feed step.

`tests/test_release.py` (slow, about two minutes) runs both scripts in a copy of the checkout: the ad-hoc image mounts
read-only with Leadertape and the shortcut, and the app verifies; the source archives are beside it, each the one
pinned, and the app's licences say where; a tagged version is refused; source pinned for a mutagen that isn't
the lock's, and an archive that isn't the one pinned; the feed's entry, both signatures, a build not higher, a changed feed or the wrong
key; and `install.sh`'s refusals.


## The disk image

A plain window, 560 × 360 points: Leadertape on the left and Applications on the right, large icons (128 points),
centered in the window as macOS's own Finder shows it, no background picture (the Finder's own, light or dark), no
toolbar, sidebar or status bar. A Finder set to show its path bar and status bar shows them anyway, across the
bottom: the window is tall enough that they never cover the names, which then sit below the middle (#30). Volume name "Leadertape", the disk's usual icon.
Compressed with LZMA (`ULMO`), about 37 MB; it's read-only by being compressed. Made by dmgbuild, pinned by hash in
`mac/release.sh` and kept in `mac/.cache`, which writes the window's `.DS_Store` itself: no Finder, no AppleScript.
The app's ".app" isn't hidden on it: the Finder hides it anyway, and hiding it marks the app in a way `codesign
--strict` refuses.


## Checking a release by hand

What no script can do, on a real copy downloaded through a browser (so it's quarantined):

- **A clean second user account** (no Homebrew, no Python): download the disk image, install, and see the first launch
  with no warning beyond "downloaded from the Internet", the microphone question, and one whole rip. With the first
  account's Leadertape quit, and with it open (fast user switching): the second's opens on a port of its own (`engine
  ready on port 8767` in its `shell.log`), recording from the same interface works in both, each rip only in its own
  account's Rips, and quitting one leaves the other running.
- **A second copy** (dragged to the Desktop as well, and opened with a recording) brings the Leadertape already open
  forward with the recording as its rip, and leaves no second Leadertape in the Dock.
- **Opened straight from the disk image:** the sheet "Move Leadertape into Applications", "It's running from the disk
  image, …", before the microphone's question; `shell.log` says where it ran from and where macOS says it was opened.
  “Quit and open Applications” shows Applications and Leadertape on the disk image; dragged across and opened from
  Applications, nothing is asked.
- **Unzipped and opened in Downloads** (zipped with `ditto -c -k --keepParent`): "Opened in Downloads, …". Dragged into
  Applications in the Finder and opened from there, nothing is asked, then or at the next launch.
- **The whole journey** through the installed app with a real turntable: New rip, Record, release info pasted while
  recording, Stop, ID, Review, Make, the report, Rips, Settings; the side roads; what only the app has (the window
  closed with only the menu bar item to go by, notifications, quitting while busy, the lid, the interface unplugged,
  files from the Finder and the Dock, Locate…, an external drive); light and dark; each "Open System Settings" on
  macOS 14, 15 and the current one, against `src/leadertape/system_settings.json` (what's seen goes in its `checked`);
  macOS 14 in a virtual machine; and with the firewall on (a question, if any, must name Leadertape, not
  "python3.13"), then with "Block all incoming connections". Each difference is fixed, or written down as intended.


## Updates

Leadertape updates itself with **Sparkle 2** (`mac/Sources/Leadertape/Updates.swift`), from its release archive,
pinned by its SHA-256 and fetched by `mac/sparkle.sh` into `mac/.cache/sparkle`, never by Swift Package Manager (so
nothing asks for the keychain). The Swift package's binary target is that folder. In the bundle,
`Contents/Frameworks/Sparkle.framework` without its XPC services (they're for sandboxed apps), signed inside out with
the hardened runtime: `Autoupdate`, `Updater.app`, the framework, then the app. Its licence is in the bundle's.

**What a person sees.** A check by itself once a day, when "Check for updates automatically" is on, and "Leadertape ›
Check for Updates…" whenever asked. A newer version shows a window with what's new and "Install Update"; it
downloads, checks the download, replaces the app and opens it again. Nothing is installed without "Install Update".

**`Info.plist`:**
- the feed (`SUFeedURL`, `https://leadertape.app/appcast.xml`) and the key (`SUPublicEDKey`);
- a check a day (`SUScheduledCheckInterval` 86400). Sparkle's "at launch" is a check when a day has gone by since the
  last, not one at every launch, so each copy asks for the feed about once a day, and the Worker's daily count is close
  to the number of copies in use;
- nothing installed by itself (`SUAllowsAutomaticUpdates` and `SUAutomaticallyUpdate` off, so Sparkle's question offers
  only "Check Automatically");
- no system profile (`SUEnableSystemProfiling` off): the only thing sent is the request for the feed, whose User-Agent
  names the version, which is what the Worker counts;
- the download's signature checked before it's unpacked (`SUVerifyUpdateBeforeExtraction`), the feed itself signed
  (`SURequireSignedFeed`) and naming the app (`SURequireFeedBundleIdentifier`), and no installer packages
  (`SUAllowsPackageUpdates` off).

An update is installed only with the EdDSA signature of the key in `Info.plist`, from a feed signed with it, and signed
with a Developer ID of the same team as the copy.

**The switch and Sparkle are one** (`UpdateSwitch`). Once "Check for updates automatically" has been switched in
Settings, Sparkle's `automaticallyChecksForUpdates` follows it, from launch and as it's switched, so Sparkle never asks.
Until then Sparkle asks once, at the second launch ("Check for updates automatically?", “Don't Check”, “Check
Automatically”), and the answer sets the switch, in Settings at once if it's showing. Before the answer, the switch
shows on and Sparkle doesn't check.

**Never in the middle of something** (`UpdateWait`), from what the engine's `activity` lines say is running. An update a
check by itself finds meanwhile shows nothing (Sparkle's gentle reminders), and its window comes once nothing runs. A
check the person asks for is shown at once. "Install Update" while something runs downloads and checks it, then
Sparkle's relaunch is postponed, and a sheet says why, with the engine's own heading for quitting: "A record is being
recorded." "The update to Leadertape 0.2.0 waits until that's finished. Then it's installed, and Leadertape opens
again." Once nothing runs, it's installed and Leadertape opened again. Quitting meanwhile asks as it always does;
once Leadertape has quit, Sparkle's installer installs the update without opening Leadertape again (the person quit).

**What's new** is `CHANGELOG.md`'s entry for the version, put into the feed as Markdown (`<description
sparkle:format="markdown">`).

**Where it's published:** the disk images as the GitHub releases; the feed at leadertape.app, served byte for byte by
the Cloudflare Worker in `site/`, which counts each day's checks by version (site/README.md). Only the feed's address
is written into every copy (each entry carries its own download address).

**Checked by `mac/check.sh`**, last: two copies of the app in a temporary folder, N and N+1, each changed only in its
`Info.plist` (a throwaway key, a defaults domain of their own, `app.leadertape.check`, deleted after, and the mark
`LeadertapeCheckCopy`, so they quit at once if opened other than for a check), N+1's disk image and feed served on
127.0.0.1 (`LEADERTAPE_UPDATE_FEED`, obeyed only in a launch for a check). A download not signed with the key, and a
feed changed after it was signed, are refused, and N stays N. While N records, N+1 waits, and is installed once the
recording is saved, with N's rip. N+1's second launch has Sparkle's question, answered "no", and the switch is off.
Then N again, quitting with the update waiting: Sparkle installs N+1 without opening it, and nothing is left running.
Under `LEADERTAPE_UNSEEN` Sparkle shows nothing: its user driver is `CheckDriver`, which writes what would have been
shown into the info file. A launch for a check otherwise has no updater, so it never asks the real feed or writes
into the person's preferences. `swift test` holds `UpdateWait` and `UpdateSwitch` to the above.

Sparkle downloads into `~/Library/Caches/app.leadertape/org.sparkle-project.Sparkle`, and empties it after.


## While developing

`mac/install.sh` builds signed with `LEADERTAPE_SIGN_IDENTITY` and replaces `/Applications/Leadertape.app` (or the one
in `LEADERTAPE_INSTALL_DIR`), copying beside it first so a copy cut short leaves the old one. Not ad hoc: an ad-hoc
signature changes with every build, and macOS then forgets the microphone permission. Without the identity it refuses,
unless told `--ad-hoc`. It refuses too while that Leadertape is running, and an app built with `check.sh`'s hooks.


## What can't change once a copy ships

| | Why it can't change | What it is |
|---|---|---|
| The address updates come from | Written into every copy | `https://leadertape.app/appcast.xml`, served by the Worker in `site/` |
| The update signing key | Lost, no installed copy can be updated again | The login keychain (account "leadertape"), and the password manager |
| The bundle identifier | Permissions and settings hang off it | `app.leadertape`: the domain, reversed |
| The build number's scheme | Sparkle offers only a higher number than the copy's: a scheme giving lower numbers would strand every copy out there | From the version, 0.1.0 is 100 (`mac/build-number.sh`); a new scheme can only start above the last number |
| The licence | Hard to change once others hold copies | GPL-3.0-or-later: `LICENSE` |

The domain is bought with auto-renew on. `.app` addresses are HTTPS only.


## What comes round every year

- **The Apple Developer Program**, 99 US dollars. If it lapses, copies already notarised keep working, but nothing new
  can be signed or notarised until it's renewed.
- **The Developer ID certificate.** Made from the G2 Sub-CA, it expires a year after it's made. Copies already signed
  keep working, as they carry a secure timestamp. Before it expires, make a new one as in
  [what the Mac needs](#what-the-mac-needs-once) (G2 again), and keep its `.p12`. The new one has the old one's name,
  and with both in the keychain `codesign` can't tell which is meant: set `LEADERTAPE_SIGN_IDENTITY` to the new one's
  SHA-1, as `security find-identity -v -p codesigning` shows it, or delete the old one once it has expired.
  Permissions and Sparkle's check go by the team ID, which stays the same, so a renewed certificate shouldn't make
  macOS ask for the microphone again: check that at the first renewal (`mac/install.sh`, then open it).
- **The domain**, leadertape.app, renewed by itself: keep the card it's charged to up to date.
- **A new macOS each autumn.** Signing, permissions and the web view tighten most years. Try the app on the beta in
  summer; go through [checking a release by hand](#checking-a-release-by-hand) on the release.
- **Safari's engine arrives with macOS, not with the app.** A system update can change how the page behaves with no
  release of Leadertape's. The browser tests in WebKit (mac-app.md, "Checking it"), on the newest macOS, are the early
  warning.
- **What's inside the bundle ages.** Python 3.13 has security fixes until October 2029; numpy and scipy leave old
  Pythons behind after a few years; ffmpeg has security fixes of its own. Once a year: move the pins in
  `mac/build.sh`, `mac/requirements.lock` (`mac/build.sh lock`) and `mac/build-ffmpeg.sh`, run everything, release. A
  new mutagen in the lock needs the source pinned for it in `mac/release.sh` moved with it (`release.sh` says so). A
  new scipy is refused by `mac/build.sh` if anything but `scipy.odr` links GCC's runtime libraries (mac-app.md, "The
  bundle"). The pins are what make an old version buildable again.


## When it breaks in someone else's hands

- **Their errors aren't seen.** There's a log (`~/Library/Logs/Leadertape/`), and "Show the log" on a failed start, and
  no crash reporting. People attach the log to an issue in the public repo.
- **Interfaces vary.** The first people to use it will have audio interfaces and macOS versions nobody here has tried.
- **The lookups can go away.** Discogs, MusicBrainz, the Cover Art Archive and Bandcamp can change their pages or
  their terms. The typed tracklist is the way in that can't break: it stays first-class.
