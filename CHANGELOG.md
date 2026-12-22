# What's new in Leadertape

Each version's entry is what Leadertape's update window shows as "what's new": `mac/release.sh` puts the newest one
into the update feed. An entry is a `## <version>` heading, then a few plain lines for the person updating, grouped
under `### New` (what they can do now), `### Improved` (what works better) and `### Fixed` (what went wrong and
doesn't now), leaving out a group with nothing in it. No dates or commit names: the feed has the date.

## 1.3.0

A smaller app that opens faster, and a better way of keeping your edits (no user-facing changes).

### Improved

- Leadertape takes up a third less space: 135 MB, down from 200. Its download is 37 MB, down from 54.
- It opens a little faster.
- The things you set by hand (e.g. a track's start and end, its details and the warnings you've dismissed) are kept with that track.
- Rips are saved in a new format. Rips from earlier versions open as they were, but one you change or make in this version can't be opened in an older Leadertape.

### Fixed

- Two tracks with the same title each keep their own warnings, and choosing a cover settles only its own release's.
- A recording with a cover picture Leadertape can't read no longer stops its files being made.
- Progress bars fill one block at a time, even when progress comes in quickly.
- "Send a test notification" always says where to look if you don't see one.

## 1.2.0

Improvements to every aspect of audio restoration, and new fixes for turntable speed and record wow.

### New

- Mark a specific click: press C as you hear it, or right-click it on the waveform, and Leadertape finds and cleans it. "Only marked", under Clicks, cleans those and nothing else.
- Turntable speed: if you let the needle ride the locked groove for 15 seconds or so at the end of a side, Leadertape measures how fast the turntable ran. If it was off by 0.1% or more, it can be corrected.
- Wow: when a record's hole is off-centre, held notes rise and fall once a turn. Leadertape measures it from the music, and can correct it when it's deep enough.

### Improved

- Clicks are separated from the music much better, so more are found under loud music, and only the click is taken out.
- Crackle repair leaves kicks and buzzy synths alone, fixes ticks that are close together, and works as well at 96 kHz as at 48.
- Hiss reduction is Leadertape's own now. It learns each side's hiss from the lead-in, the gaps and the run-out, and takes out what you ask for however loud the recording is.
- Mono bass no longer smears the stereo image above the bass.

### Fixed

- The last track ends with the music, not where the needle was lifted from the locked groove.
- A rip in review can still be changed after macOS empties Leadertape's cache.
- Release info typed just as the box opens is no longer lost.
- Leadertape stays hidden when it's opened hidden, such as at login.

## 1.1.0

Search for your record. 
MusicBrainz added as a data provider.

### New

- Search for the release in the release info box: type the artist and album, or the catalogue number on the spine, and pick your pressing from what Discogs and MusicBrainz find, vinyl first.
- The pressing you pick is checked against the recording. If its tracks don't line up with the gaps, or a side looks to have been recorded at the wrong speed, Leadertape says so before it IDs the tracks.
- MusicBrainz release links work as Discogs links do, and a Discogs release without track lengths gets them from MusicBrainz when it can.
- Monitor plays the interface's input through the Mac's speakers or headphones, on New rip and while recording. It can be turned on and off without stopping the recording.
- When files are made, a check and "MP3s made" say so, with a small flourish now and then.

### Improved

- The meters listen as soon as New rip opens, with no button to press.
- Progress bars fill a block at a time, on the page and on the Dock icon.
- A rip held up while a record is being recorded says so, in a warning.
- "Replace files" lists only the tracks.
- At launch, Leadertape's name and version show, then move up into the title bar.
- The pointer shows what a click does.
- Apple Music links are no longer read: links to Bandcamp, Discogs and MusicBrainz are.

### Fixed

- Monitor never plays a microphone, the Mac's, a display's, an iPhone's or Bluetooth headphones', so it can't feed back.
- A pressing picked no longer makes the release info box grow by a line.
- The dots behind the page no longer flash brighter while the window is resized.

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
