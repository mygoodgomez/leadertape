# What's new in Leadertape

Each version's entry is what Leadertape's update window shows as "what's new": `mac/release.sh` puts the newest one
into the update feed. An entry is a `## <version>` heading, then a few plain lines for the person updating, grouped
under `### New` (what they can do now), `### Improved` (what works better) and `### Fixed` (what went wrong and
doesn't now), leaving out a group with nothing in it. No dates or commit names: the feed has the date.

## 1.0.1

Small improvements after 1.0.

### Improved

- Settings › Files & Output lists Output format first, then Folders, then Names.
- Help balloons are wider, so what they say takes fewer lines.
- "Drawing the waveform" has its spinner on the left, as Leadertape's other waits do.

### Fixed

- Leadertape only ever runs its own code, even when it's started from a folder that holds other code by the same name.

## 1.0.0

Leadertape 1.0, out of beta.

### Fixed

- When the interface stops while a side records, Leadertape asks whether it was unplugged or switched off, or whether the Mac went to sleep, as any of those stops it.
- On macOS 14, if the microphone was refused, "Ask for permission again" no longer opens System Settings without Leadertape in it. It offers to open Leadertape again, and macOS asks then.

## 0.9.0

The last beta before 1.0.

### New

- The dots behind the page move gently, and keep still when Reduce motion is on.

### Improved

- Tracks are found better when the release has no track lengths: the needle sitting in the run-out groove, and the side change, are no longer taken for gaps between tracks.

### Fixed

- If the Mac goes to sleep while a side records (a laptop's lid closed), the recording stops and says so, instead of asking whether the interface was unplugged.
- If the drive the files go on is ejected partway, Leadertape says to connect it, instead of saying it isn't allowed to use it.
- In full screen, Leadertape's own title bar and sidebar button are at the top, with no grey bar over them.
- Settings shows the update switch as soon as you answer whether to check for updates automatically.

## 0.5.0

The first public beta of Leadertape. There are still bugs being worked out.

- Record a side of a record from your audio interface, or open a recording you already have.
- Paste a link to the release on Bandcamp, Apple Music or Discogs, or type the tracklist, and Leadertape finds where each track starts and ends.
- Check the tracks on Review, move any in or out point by ear, and make the files.
- Tagged MP3s, or AIFF, WAV, FLAC or ALAC, with the cover, named and numbered as on the release.
- Clicks and crackle taken out, if you ask, and a report of anything worth a second listen.
