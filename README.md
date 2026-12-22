# Leadertape

**Leadertape: rip vinyl into tagged tracks.**

![Leadertape's window: a rip's review, with the recording's waveform split into its four tracks on two sides, the track list below it, and the cleanup, EQ and output settings at the right](docs/readme-window.png)

Record a side of a record (or drop a recording you already have), give Leadertape its release (search for it, or give a Bandcamp, Discogs or MusicBrainz link, or the tracklist) and it finds where each track starts and ends, checks the recording, and makes tagged files: 320 kbps MP3s unless you ask for AIFF, WAV, FLAC or ALAC, or several at once. Everything is measured or looked up on your Mac: there's no AI model in the loop, and nothing to sign in to.

**[Download Leadertape](../../releases/latest)** (the disk image under the latest release), open it, and drag Leadertape into Applications. It needs macOS 14 or later, on a Mac with Apple silicon.

Leadertape is free software, under the GPL (see [Licence and source](#licence-and-source)). It can also be run from its source, as a command line and a page in the browser: see [From source](#from-source-the-command-line-and-the-page-in-a-browser).

## Ripping a record

1. **New rip.** Press **Record** to record from your audio interface (see [Recording from the audio interface](#recording-from-the-audio-interface)), or drop a recording you already have (WAV, AIFF, FLAC or MP3) on the window, on Leadertape's Dock icon, or choose it with **File › Open Recording…**. Either way it's a rip at once, with a page of its own.
2. **Release info.** Search for the release, or paste its link, or type its tracks (see [The tracklist](#the-tracklist)), before, while or after it records.
3. **ID tracks** starts by itself: Leadertape finds which of the release's tracks you recorded and where each one starts and ends (see [How it works](#how-it-works)). A notification says when it's ready.
4. **Review.** Listen, move a track's start or end if it's not right, correct a tag or the cover, and choose any cleanup for a dirty record (see [A rip, step by step](#a-rip-step-by-step)).
5. **Make MP3s** (or AIFFs, or whatever you chose: see [What's made](#whats-made)). The files go in Music › Leadertape › Processed Rips, with a report of anything worth checking.

## What it asks for

- **The microphone**, the first time it opens. macOS counts recording from an audio interface as using the microphone, so Leadertape can't record without it. Refused, every recording comes in silent and the window says where to allow it: System Settings › Privacy & Security › Microphone.
- **Notifications**, the first time one would be shown, or when you switch them on in **Settings › Notifications**. They say when a rip is ready to review, when its files are made, and when something fails or a recording stops by itself (see [Notifications](#notifications)). None are shown while Leadertape is in front.
- **A folder macOS guards** (Desktop, Documents, or a disk you plug in), if you choose one for recordings or files, the first time Leadertape records or makes files there. Refused, Settings says so, with where to allow it.
- **To be moved into Applications**, if it's opened straight from the disk image or from Downloads: from there it can't be updated. **Quit and open Applications** shows you both; **Not now** carries on.

Nothing else. It sends nothing about you or your records anywhere: it only asks Discogs, MusicBrainz, the Cover Art Archive and Bandcamp about releases (see [MusicBrainz](#musicbrainz)), and leadertape.app for updates (see [Updates](#updates)).

## Where it keeps things

| | Where | |
|---|---|---|
| **Recordings**: what **Record** records | Music › Leadertape › Raw Recordings | Changed in **Settings › Files & Output** |
| **Processed rips**: a folder of files for each rip | Music › Leadertape › Processed Rips | Changed in **Settings › Files & Output** |
| The rips, the settings and a Discogs token | `~/Library/Application Support/Leadertape/` | |
| What's worked out from each recording, the stretches you listen to, MusicBrainz's answers (searches too, and so the words searched for, for a week), and the small pictures of the pressings found | `~/Library/Caches/Leadertape/` | macOS may empty it: it's made again when needed |
| What the app did, for a report | `~/Library/Logs/Leadertape/` | `shell.log` and the engine's `engine.log` |

A recording dropped on Leadertape or opened with it is used where it is: nothing is copied. If it's moved or renamed, its rip says so, and **Locate…** finds it again (the file you choose is taken only if it's the same recording). The files made are yours, to rename, re-tag, move or delete: Leadertape doesn't keep track of them. **Delete rip** puts the rip in the Trash, with its recording if Leadertape recorded it; a recording of your own stays where it is.

Changing a folder in Settings moves nothing: a rip goes on reading its recording where it is, the next recording goes in the new folder, and files are made in the folder that's set when you make them. If a folder isn't there it's made (unless it's on a disk that isn't connected: then they say to connect it), and if it can't be written to, **Record** and **Make MP3s** say so before they start.

A newer Leadertape opens the rips and settings an older one saved. An older one that meets a newer one's says so under its title bar and leaves them as they are: it doesn't list those rips, and goes by its own defaults instead of those settings, without changing them. Settings it can't read are said and kept too; changing a setting then starts new ones, with the old file kept beside them as `settings (unreadable).json`. A rip it can't read is said and kept in the same way: it isn't listed, and the line under the title bar says where its recording is, to rip it again.

## Closing, quitting and sleeping

**Closing the window doesn't quit Leadertape**: whatever is running carries on, and clicking it in the Dock brings the window back. While a side records, the menu bar shows the time and the levels, with **Stop Recording**; while a rip is ID'ing tracks or making files, a bar on the Dock icon shows how far it's got. Each can be switched off in **Settings › General**.

**Quitting** while a record is being recorded, or while a rip is ID'ing tracks or making files, asks first (logging out and shutting down too). A recording stopped that way is kept, and an ID or a make starts again from its rip.

While any of those runs, Leadertape keeps the Mac from falling asleep by itself, and macOS doesn't slow it down for being in the background. **Closing a laptop's lid still puts it to sleep**, though, and the recording then stops there, keeping what was recorded: leave the lid open while a side records.

## Updates

Leadertape checks for a new version once a day, and as it opens, while **Check for updates automatically** is on (**Settings › General**; it asks the second time Leadertape opens), and whenever you choose **Leadertape › Check for Updates…**. A new version is shown with what's new and installed only when you say so. Never in the middle of something: while a record is being recorded, or a rip is ID'ing tracks or making files, an update waits until that's finished.

Each check fetches the list of versions from leadertape.app, which counts the checks by app version and day, to know roughly how many copies are in use. It keeps no address and no ID, and nothing else is sent. An update is installed only if it's signed with Leadertape's own key, and by the same developer as the copy you have.

## Discogs

Discogs links and lookups work in the app as they are: it carries Leadertape's own key for Discogs' API. If Discogs ever turns that key away, **Settings › Discogs** asks for a personal access token of your own (see [Discogs token](#discogs-token)).

Leadertape uses Discogs' API but isn't affiliated with, sponsored or endorsed by Discogs. “Discogs” is a trademark of Zink Media, LLC.

## MusicBrainz

[MusicBrainz](https://musicbrainz.org) is a free, open music catalog, and needs no key or token. Leadertape reads MusicBrainz release links, searches it alongside Discogs from the release info box, looks a release up there when Discogs doesn't have it, and fills in a Discogs release's missing track lengths from the very same pressing on MusicBrainz, found by its barcode, or its label and catalogue number, when exactly one vinyl release with the same tracks has them. Covers for MusicBrainz's releases come from the [Cover Art Archive](https://coverartarchive.org). Leadertape asks MusicBrainz no more than once a second, names itself and its version as it asks (`Leadertape/<version> ( https://leadertape.app )`, and nothing about you), and keeps the answers for a week in its cache, so a rip done again doesn't ask again.

## The tracklist

Any of these, typed or pasted into a rip's **Release info** box (or, from the command line, saved as a `.txt`):

**A search**, to find the link. One line that isn't a link (the artist and album, say, or the catalogue number on the spine, or the barcode) is searched for on Discogs and MusicBrainz a second after you stop typing, once it's 4 characters or more. A short line (16 characters or fewer) is searched as a catalogue number too, with or without its spaces, and a run of 11 digits or more as a barcode. What's found shows under the box, grouped by album: each album's pressings vinyl first, then the earliest, the first five and then the rest on request. The same pressing in both catalogs (the same barcode, or else the same label and catalogue number) is one row, whose link is Discogs's. Picking a pressing puts its link in the box, as if it had been pasted; **Back to the results** brings them back, without searching again. A search is never the release info itself: until a pressing is picked, the rip has none. Press Return after the first line, and it's a typed list instead.

**Checking the pick against the recording.** Once the recording is in (on a rip waiting for **ID tracks**, as soon as it's picked; while recording, when you stop), the release picked is checked against it: whether its track lengths line up with the gaps in the recording. One that doesn't (a test pressing with two tracks listed as one, a CD with a bonus track, the other side) says so, and names a pressing of the same album that does fit if it finds one, reading up to two others. **ID tracks** waits until you pick another or keep it (**Keep it**). Tracks that run into each other with no gap can't be told apart: then the check says so, and doesn't hold anything up.

**A link** to the release: a Bandcamp album, a Discogs release or master page (a master is read as its earliest vinyl pressing), or a MusicBrainz release. Leadertape reads the tracklist, lengths, year, label, styles and cover from it, and works out from the recording which tracks you recorded, by their lengths. A link to another shop (Apple Music, say) can't be read: paste its page instead.

**A Discogs page, copied.** Select from the artist and title down to the end of the tracklist (or the whole page) and paste. The title line, label and catalogue number, year, genre and styles are read; credits (`Written-By – …`), headings, buttons and everything from **Credits** or **Notes** down are left out. Like a link, it's the whole release. A Bandcamp album page pasted the same way usually works too, and is the whole release as well.

**Typed by hand**, as loosely as you like. Once it reads, the box shows the release **ID tracks** will look up for it (found by the same lookup, which ID tracks then uses rather than asking again), and **Not this one?** opens the others found for its artist and album: picking one adds its `Link:` under the first line, with the tracks as typed.

```
DJ Chupacabra – Modem (HAWS009)
side a
1. Modem [5:41]
2. Second Track 6'02"
side b
1) Another One
```

or in Leadertape's own form:

```
Artist: DJ Chupacabra
Album: Modem
Cat: HAWS009

A1  Modem            5:41
A2  Second Track     6:02
B1  Another One      4:30
```

- A typed list is what you recorded, in the order you recorded it.
- The first line can be `Artist – Album`, with a catalogue number or year in brackets; or use `Artist:` and `Album:` lines. A new `Album:` partway down starts another release.
- One track per line. The position (`A1`, `B2`, `1.`, `1)`, or `Side A` above numbered tracks) and the length (`5:41`, `(5:41)`, `[5:41]`, `5'41"`, or on its own line below) are optional; lengths help place each track. A title that only looks like a position, such as *A Love Supreme* or *99 Problems*, is kept whole.
- For a compilation, leave out the artist and write each track as `Artist – Title`.
- More lines, all optional: `Link:` (the release, so its cover, year and lengths come with it), `Cat:`, `Year:`, `Label:` (`Label – CATNO` works), `Genre:` (wins over the genre table), `Style:` (fed to the genre table), `Art:` (a link to a cover image, or the whole path of an image on this Mac, such as `~/Pictures/sleeve.jpg`: a JPEG or PNG is tagged as it is, and any other image is made into one, as below), and `Tracks: A1, B2` under a link, to say which of its tracks you recorded.
- Misspelt or reworded header lines (`Artsit:`, `Catalogue number:`, `Released:`) are read, and the page says how. Lines starting with `#` are ignored. The older form, one `Title | Artist | Album | m:ss` line per track, still works.

## A rip, step by step

A rip's page has a strip across its top that says how far it's got: **Record** (for a recording made in Leadertape), **Release info** (while it waits for it), **ID tracks**, **Review**, **Make MP3s**.

1. Search for the release in the **Release info** box, or paste its link or its tracklist there, on New rip or on the rip's page, before, while or after it records. As you type, the page says what it read (the release, how many tracks, whether the recording decides which are on it, anything it read loosely) or what it needs from you. On New rip, the box shows the three ways to give it while it's empty (a search, a link, a typed list), and once it reads, what it read beside the tracks it lists; **Format**, by the typed list while the box is empty, explains the forms release info can take. On the rip's page it's kept as you type. Dropping or choosing a `.txt` file puts it in the box. When a rip starts, its release info moves into the rip's own folder. The cleanup, volume and output start as set in **Settings** (New rip says which); you change them while reviewing.

   Every recording is a rip, from the moment **Record** is pressed or a file is dropped. **Delete rip** puts the rip in the Trash, and its recording with it if Leadertape wrote it: one recorded in Leadertape, or, in a browser, the copy of a file dropped on the page (the cue sheet beside it goes too). A recording of your own, used where it was, stays where it is, and so do any files made.

   A recording that's moved, renamed or deleted (or on a disk that isn't plugged in) can't be heard, have its tracks ID'd or its files made: the rip says "Can't find “side-a.wav”." and where it was. Put it back, or plug the disk in, and the rip finds it by itself. **Locate…** finds it where it is now: the file chosen is taken only if it's the same recording (by its checksum, which the rip keeps), and the rip reads it there from then on.
2. **ID tracks** starts by itself when there's release info (at **Stop**, for a recording made here), and shows each step as it happens. You can close the window; the rip carries on, and a notification says when it's ready.
3. Review what was found, with the whole recording as a waveform:
   - Under the waveform: **Play**, the playhead's time in the recording and in the track playing (from its start, as in its file), what to hear (**Original**, the recording with no cleanup or EQ; **Cleaned**, as the track will sound; **Removed**, what the cleanup takes out), switched at the same spot while it plays, and the zoom.
   - **Things to check** are only what asks for something: a track change Leadertape is unsure of, a track that may be cut off, a track it's unsure was recorded, a track that's clipped or drops out (**Show** goes to where it first does), a recording that's too quiet, hum, the wrong speed or a channel fault, a tag or cover to put right. They're grouped by kind, each with chips for the tracks it's about and a button that shows the track change or the track's ending on the waveform, or opens the track. Hover over a heading for what it means. Setting a track's start or end takes what's about where that track sits off the list (whether it's cut off or out of place, and the track change on that side); **Dismiss** (**Looks right**, for a track change) takes the whole group off, and it stays off as you edit. Tracks with something to check have their number in orange in the track list. What's only worth knowing (the limiting cap reached, peaks) is under **Notes**.
   - **Track changes**: J and K go to the previous or next start or end, in order (track 1's start, its end, track 2's start…), and select it to nudge; the track changes to check are marked in orange on the overview, and selecting one says why under the waveform.
   - **Tracks**: one line each, with lengths against the release. Click one to correct its title or artist, set its start and end, or hear how it starts and ends. Each release has a heading over its tracks, with its cover, label, catalogue number, year and genre; **Edit release info** there corrects the album, album artist, year and genre, and changes the cover: choose an image, or drop one on the cover. A JPEG or PNG is tagged as it is (not cropped or resized, so a square one is best), up to 20 MB. Any other image (an iPhone's HEIC, WebP, AVIF, GIF, TIFF or BMP, up to 100 MB) is made into one at its own size, as those two are the only covers every format's tags hold and every DJ app reads: a photo (HEIC, AVIF, most WebPs) becomes a high-quality JPEG, and the rest a PNG, keeping any transparency (a JPEG if the PNG would be over 20 MB). A moving GIF or WebP gives its first frame. **Revert**, under a cover you chose, goes back to the one the release came with. Clicking the cover in a release's heading opens it too.
   - **EQ**, in the column at the right, as the cleanup and output are: a low shelf, a bell and a high shelf, drawn over a live spectrum of what's playing, to match a record or cartridge to how the release should sound (too bright, dull, boomy or recessed). Drag a dot sideways for its frequency (low shelf 20–500 Hz, bell 100 Hz–10 kHz, high shelf 1–16 kHz) and up or down to cut (up to 6 dB) or boost (up to 4 dB); scroll over the bell's dot to make it wider or narrower (Q 0.3–4), and double-click a dot to make its band flat. Switched on, it starts as a high shelf cutting 4 dB above 11 kHz. You hear it straight away on **Cleaned** (the page runs the same filters ffmpeg will), and changing it switches to Cleaned; **Original** is the recording without it, to compare. **Reset** puts it back to where it starts. It's applied to every track before the volume, so the loudness target allows for it. It isn't part of the cleanup presets.
   - **Starts and ends**: each track's start and end are the lines flagged START and END on the waveform (dashed while automatic: the music plus 200 ms of silence), and what's between one track's end and the next's start is hatched. On the overview above, each track is a box over the waveform, ruled at its start and end, with its number in it: click one to bring its start into the zoomed view. Drag one (past the next track's start, it pushes that along, or the one before's end), click one to select it and nudge it 10 ms with ← and → (100 ms with ⇧), press I or O to set it at the playhead, or type its time or use **Set start to playhead** (or **end**) in the track's row, to leave out a false start, too much silence, or crackle and noise. Anything outside them isn't in the track's file, and the edge fades over at least 200 ms so the cut doesn't click. **Auto** puts one back where Leadertape had it, and **Revert** both. There's no start time to skip: set the first track's start instead (`--start` stays on the command line).
   - **Cleanup**: change any step, or the volume (peak, as recorded, or loudness), while listening. Zoomed in, the clicks that will be repaired are marked in orange. **Clean this track**, in a track's row, leaves one out.
   - **A click the cleanup leaves in**: press C as you hear it, or right-click where it is on the zoomed view and choose **Clean a click**. Leadertape looks for it (C while playing: in the 0.6 s before you pressed it, allowing for the Mac's output delay; C while stopped: 50 ms either side of the playhead; a right-click: a few pixels either side) and flags it CLICK under the waveform, orange where it found one, grey where nothing stood out (zoom in and right-click on the click itself). It's listed under the Clicks row, "N marked by hand", with **Listen** (it from 1.5 s before, cleaned) and × to take the mark off; ⌘Z undoes a mark too. Marked clicks are cleaned only inside a track, and only while Clicks is on: **Only marked** cleans them and nothing else. The report says how many were cleaned, and why any weren't.
   - **Output**: what this rip makes, as under [What's made](#whats-made): the format (one; `--format` can make several), MP3 quality, bit depth and sample rate, the cue sheet, and the file and folder names, with where the first track's file will go (`Music › Leadertape › Processed Rips › Artist - Album › Artist - Title.aiff`).

   Every change is saved as you make it; ⌘Z undoes. Press **?** for the keyboard shortcuts.
4. **Make MP3s** (or **Make AIFFs**, **Make files** for several formats, and so on). The files are made a track at a time, each cleaned and then made before the next one starts. Meanwhile the page lists the tracks as a checklist: each is ticked off when it's made, with a play button for its file, and the one being made says what's being done to it ("Cleaning", "Making the file") with a bar for how far the track has got. The bar fills once for each track, cleaning and making it together, and is full when the track's done. The title bar's "Making files // 3 of 12" has a thin bar under it for how far the whole make is. Once they're made, the page says so: a check and "MP3s made" (how many, how long, how big), and from the check a flourish that runs out across the moving dots, one of five picked at random (none under Reduce motion). Under that, the files: a row per file, to play (the MP3 if one was made, as every browser plays it; otherwise FLAC, WAV, ALAC, then AIFF, which only Safari plays) with its waveform and loudness, the folder they're in, and **View report**, which opens the report over the page: what was made and where, anything to check first, the tracks, and how the cleanup and volume went, with **Download Markdown** for the same report as the file beside the tracks. That screen is shown once: a make that finishes while the page is closed (there's a notification) shows it the next time the rip is opened, and after that the rip opens to its review, with "Made", the folder they went in and "View report" over it; pressing the folder shows it in the Finder with the rip's files selected (with a folder for each release, those folders).

   The rip is the document; the files made from it are exports, as PNGs are from a PSD. Once made they're yours, to rename, re-tag, move or delete, and Leadertape doesn't keep track of them: the review says they were made, and nothing about where they are now. Change anything afterwards and the rip stays made. **Make MP3s** is in the review's bar to make them again from the rip as it is then; if files with the same names are already there (from the last make, or anything else), it asks before replacing them. A make that stopped, tried again, asks too, but not about the files it had written itself. The report says how the files were made, and doesn't change with what's changed since.

A sidebar on the left of the window has **New rip**; **Rips**, with how many there are; **To review**, with how many wait on you (release info to give, a recording to look at, or tracks to review); the eight newest rips under **Recent**, each with its status; the interface **Record** records from; and **Settings** (⌘,). The toggle at the top left (⌃⌘S) collapses it to a strip of icons 30 px wide (a + for New rip, a record for Rips, an eye for To review, with a mark when something waits on you, each recent rip's cover, and a gear for Settings; each says what it is when pointed at), and the page remembers that; in a window narrower than 1100 px it's the strip, and the toggle opens it in full over the page. The title bar shows what's running anywhere: the recording, and the rip ID'ing tracks or making files, each a link to its rip. Every rip is listed under **Rips**, and can be opened, retried if it failed or was stopped, or made again. Deleting a rip puts it in the Trash, and its recording with it if Leadertape wrote it (unless another rip uses the same recording); a recording of your own stays where it is, and so do the files made. Put Back in the Finder brings back what's in the Trash: the recording is then a file like any other, to drop on New rip if you want a rip of it again.

## Recording from the audio interface

**Record**, on New rip, records straight into the Recordings folder, as a 24-bit WAV, a whole record side after side. While New rip is the page in front (or Settings › Recording, or a rip waiting for its recording), the interface selected is listened to, for its meter (nothing is saved), even when it's the Mac's own microphone; leaving the page, or hiding it, stops that, and **Record** carries straight on from it. If it stops by itself (the interface unplugged), it starts again by itself; if it can't, the line under the meter says why, and it's tried again when the window comes back to the front or the list of interfaces changes. Pressing **Record** makes the rip, named after when it started ("Recording, Today at 21:06") until it has a release, and its page shows the recording as it's made:

1. The interface and which pair of its inputs (for one with more than two; one, for mono), with the sample rate it's set to beside them. It records at that rate: Leadertape doesn't change it, as it's the interface's, for every app using it; set it in Audio MIDI Setup or the interface's own app. The interface and inputs are remembered, and can be set in **Settings** too; the sidebar shows them. With no interface, New rip says so, with a button to list them again once it's plugged in. Optional release info (a release link or the tracklist), given now or while it records, starts **ID tracks** by itself at **Stop**.
2. The level: play the loudest part of the record, and the line under the meter says how many dB to turn the gain up if the loudest parts peak below −16 dBFS (the area highlighted on the meter runs from −16 to −6), or down if they clipped. Loud but not clipped is fine. **Measure again** forgets the peak held, and any clip before it.
3. Press **Record**, then drop the needle. The first seconds with the needle up are how it tells the needle up from the groove's noise and the music.

**Monitor** (the headphones button beside the meters, on New rip, a rip waiting for its recording, while it records and in Settings › Recording) plays the input through the Mac's output as it comes in, so you can hear the needle drop, a skip, a hum or the side ending. It plays to the Mac's current output (the one in Control Centre's Sound menu) and moves with it when that changes; how loud is the Mac's volume (or the interface's own knob, if that's the output), as Leadertape adds no gain of its own. It can be turned on and off at any time without stopping the recording, and stays as it was left, between recordings and launches, on every page. It plays whenever the page listens, so it's heard as soon as New rip or Settings › Recording opens. It runs in a process of its own, beside the recorder's, so a hiccup in it is heard, never recorded; it's a little behind, so if the interface has direct monitoring, use that. It never plays a microphone: the Mac's, a Studio Display's, an iPhone's or Bluetooth headphones' (its button is greyed out then), so it can't feed back through the speakers. If it stops by itself (the output gone, with none to move to), the button turns off for that recording and says why; the next recording starts with it on again.

While it records, the page shows the time recorded, the disk time left, L/R meters with peak hold and clip lights (click a clip light to reset it), the last six minutes as a waveform, the newest at **Now**, with each minute marked, and what's happening: Waiting for the needle, Lead-in, Playing, Between tracks, Run-out, Needle up. Playing holds for 2 s after the music dips, so a fade doesn't flicker to Between tracks. Between tracks becomes Run-out after 20 s of only the groove's noise, or once a locked groove's click has come at the same point of six turns of the record in a row, whichever is first. The groove's noise is learned again on each side, from its lead-in, even when it wavers by several dB. Advice comes while the part it's about is playing, with the same measures and thresholds as **Things to check** after a rip:

- **Start the side again**: no signal, clipping (in the music, not a needle drop's thump), a dead channel, or the computer missing audio.
- **To fix before the next record**: too quiet, hum, a channel wired the wrong way round, unbalanced channels.
- Notes, with no heading: the side has finished, the needle's been up a while, the disk is getting full.

**Stop** saves the recording and gives it to the rip: **ID tracks** starts, with release info, and otherwise the rip asks for it. **Start again** (while it records, or after, until the tracks are ID'd) throws the recording away, to the Trash (Put Back in Finder brings it back), and keeps the rip, waiting for you to press Record again. With **Auto-stop recording when the record ends** switched on in **Settings** (it's off to start with), it stops by itself once the needle has sat in the run-out groove, or been lifted, for the time chosen there after the music: 30 seconds to 5 minutes, a minute to start with. Flipping the record within that time carries the recording on. It also stops by itself, keeping what's recorded, when the disk is about to fill up.

One recording is made at a time, and recording and making a rip's files never run at once (both are heavy on the disk): **Record** waits, saying why, while files are made, and rips waiting to ID tracks or make files wait while something records.

When something goes wrong, what's recorded is kept:

- **The interface unplugged or switched off** (or a virtual device). macOS doesn't tell the recorder: the audio either stops coming, or carries on from the Mac's microphone as if nothing happened. So the recorder asks macOS twice a second whether its device is still there, and stops by itself if it's gone, or if no audio has come for 3 s. The recording is saved, and its rip says when and why it stopped. ID'ing tracks doesn't start by itself, as the recording may be cut short: **ID tracks** or **Start again**. If the interface sends digital silence instead, the page says so (**Start the side again**) and the recording carries on.
- **The Mac going to sleep** (a laptop's lid closed, or Sleep from the Apple menu). The record plays on, unrecorded, so the recording stops there. macOS often stops the interface first, as it gets ready to sleep, so the rip asks whether the interface was unplugged or switched off, or the Mac went to sleep; if the Mac is seen to sleep first, it says so.
- **The disk full, or the drive ejected.** Recording stops a little before the disk is full. If writing fails anyway, the rip says why, keeping what was written.
- **Leadertape or the Mac stopping mid-recording.** If Leadertape is killed, the recorder (a process of its own) stops and saves the recording. If the Mac stops, the file is readable up to a few seconds before: the next time Leadertape starts, it's repaired and given to its rip (or, if that rip is gone, to a new one), which asks for its release info.
- **The recorder stuck.** If it doesn't start within 20 s, or stop within 20 s of being asked, it's stopped, and what it recorded goes to its rip.

The recording runs in its own process, through PortAudio, with a large buffer, so a busy page or server doesn't make it miss audio. The file's header is rewritten every 5 seconds, and it becomes RF64 past 4 GB (about 2 hours of stereo at 96 kHz, 4 at 48 kHz). If Leadertape or the Mac stops while recording, the recording goes to its rip when Leadertape starts again. What was measured while recording is kept, so **ID tracks** doesn't read the file again.

The first time, macOS asks whether Leadertape may use the microphone (from source, the app that started `leadertape serve`, such as Terminal). If it was refused, every sample comes in silent and the page says where to allow it: System Settings › Privacy & Security › Microphone.

**Settings** sets what new rips start with (cleanup, volume, what they make, and what the files are called; each rip's review can change them for that rip), where recordings and files go, the interface to record from and auto-stop, which notifications are sent, and, if Discogs needs one, a Discogs token. If Leadertape's engine stops, the window says so, with **Try again**.

## Notifications

Leadertape shows a notification when something happens that you may not be watching, and clicking it opens the rip. **Show system notifications**, under **Notifications** in **Settings**, turns them all off or on; while it's on, each can be switched off on its own. They're all on to start with:

- **Ready to review**: ID'ing tracks finished.
- **Files made**: making the files finished.
- **Something failed**: ID'ing tracks or making the files stopped with an error (not when you stopped it).
- **A recording stopped by itself**: the interface went away, the disk is almost full, or the recorder stopped, while the record is still playing.
- **A recording reached the end of the record**: with **Auto-stop recording when the record ends**, the run-out groove has played, or the needle's been up, for the time chosen after the music.

Switching them all off keeps which ones were on, for when they're switched back on. A change counts from the next notification. **Send a test notification** sends one whichever are switched on, to check that macOS shows them.

## What's made

To start with, a rip makes 320 kbps MP3s peaking at −1 dBFS, named `Artist - Title.mp3`, in a folder named `Artist - Album`. **Settings › Files & Output** sets what new rips make, and a rip's review can change it for that rip (**Output**). From the command line, these options do the same:

```
leadertape --format aiff,mp3 --bits 24 --rate max48 --name "{position} {artist} - {title}"
leadertape --cdj                 # AIFF, 24-bit, at most 48 kHz: plays on any CDJ
```

- `--format LIST`: one or more of `mp3`, `aiff`, `wav`, `flac` and `alac` (Apple Lossless, as `.m4a`), comma-separated. With more than one, each format goes in its own folder (`AIFF/`, `MP3/`) inside the rip's folder.
- `--mp3 320|256|192|v0`: the MP3s' quality. 320 kbps constant bit rate (the default) plays everywhere; 256 and 192 kbps are constant too, and smaller (192 is about 60% of 320's size); V0 is variable and a little smaller than 320, but some DJ players show a variable-rate MP3's length or seek in it less exactly.
- `--bits 16|24`: the lossless files' bit depth. 24 (the default) keeps everything a 24-bit recording has. 16 is for players that need it, and is dithered (TPDF): quiet passages and fades turn into a little noise rather than distortion.
- `--rate source|44100|48000|max48`: the lossless files' sample rate. `source` (the default) keeps the recording's; `max48` keeps 44.1 and 48 kHz and brings 88.2 and 176.4 kHz down to 44.1 kHz and 96 and 192 kHz down to 48 kHz, the most many DJ players take. Changing the rate uses the SoX resampler at its highest quality.
- `--cdj`: the same as `--format aiff --bits 24 --rate max48`. It can't be combined with those three.
- `--level peak|as-recorded`: see [Level](#level).
- `--name TEMPLATE` and `--folder-name TEMPLATE`: see [File and folder names](#file-and-folder-names).
- `--archive`: also write a cue sheet beside the recording: see [The cue sheet](#the-cue-sheet).

WAV files get a plain PCM header (some players refuse the extended kind ffmpeg writes for 24-bit) and their tags twice: as ID3, which DJ software and most players read, and as RIFF INFO for the few that read only that, which holds no cover or album artist. AIFF is the better choice for tags; WAV is there for players that need it.

### Level

- `peak` (the default): every track's peak is brought to −1 dBFS, so tracks recorded at different levels come out alike.
- `as-recorded`: no gain at all, so the tracks keep the levels they had on the record, relative to each other. At 24-bit from a 24-bit recording at its own rate, the samples between the fades are the recording's, unchanged. The one exception: if the EQ or the cleanup takes a track over 0 dBFS (or a 32-bit float recording is over it), it's turned down just enough to peak at −0.1 dBFS, and the report says so. An MP3 can still be turned down a little more, if encoding it made peaks at or above −0.1 dBTP.
- `--loud` (see [Cleaning up dirty vinyl](#cleaning-up-dirty-vinyl)) brings each track to a loudness instead, and can't be combined with `--level as-recorded`.

### File and folder names

`--name` sets the files' names (without the extension) and `--folder-name` the folder they go in, under `--out`. Either is made of text and these fields:

| Field | What | Example |
|---|---|---|
| `{artist}` | the track's artist | Artist |
| `{title}` | the track's title | Title (Original Mix) |
| `{album}` | the release | Album EP |
| `{album_artist}` | the release's artist | Artist |
| `{label}` | the label, from Discogs or a `Label:` line | Label |
| `{catno}` | the catalogue number, from Discogs, or a `Cat:` or `Label:` line | CAT001 |
| `{year}` | the release's year | 1996 |
| `{genre}` | the genre | House |
| `{position}` | the track's place on the record | A1 |
| `{number}` | its number on the release, two digits | 01 |
| `{total}` | how many tracks the release has | 4 |
| `{date}` | the day the recording was made | 2026-12-07 |

A field that's empty for a track drops out, with the separator next to it and any brackets around it, so `{catno} - {artist} - {title}` names a track with no catalogue number `Artist - Title`. In the folder name, `/` makes subfolders: `{album_artist}/{album} [{catno}]`. Characters a file name can't have are replaced with `-`, and a name that two tracks share gets ` (2)`. A recording with two releases on it makes a folder for each, with the report in the first. If a folder name comes out empty (a rip with no artist or album, say), the folder is `Vinyl Rips <recording date>`. **Settings › Files & Output** shows where a track would go, and what it would be called, as you type.

### The cue sheet

**Cue sheet** (`--archive`) also writes two files beside the recording, named after it: `<recording>.cue`, a cue sheet of where each track starts, for players and editors that open one, and `<recording> - splits.json`, with each track's exact in and out points (a cue sheet counts only in 75ths of a second). Its `format`, 1, says which form it's in, for anything that reads it; one that Leadertape 1.2 or earlier wrote is the same without it. The recording itself isn't copied or changed. Making the files again writes both again, without asking; a file of either name that Leadertape didn't write for this recording is left as it is, and the report says so. If nothing can be written where the recording is, the report says that, and the tracks are made all the same.

## Cleaning up dirty vinyl

Off unless you ask for it: in **Settings › Cleanup**, for new rips, or in a rip's review. From the command line, with these options. With none of them, nothing about the audio changes.

```
leadertape --clean                 # standard: derumble + declick
leadertape --clean light           # derumble + gentle declick
leadertape --clean heavy --loud    # derumble + declick + decrackle + 6 dB dehiss, then loudness
leadertape --declick strong --dehiss 6 --clean-tracks 2-3 --keep-removed
```

| Option | What it does | How |
|---|---|---|
| `--clean [light\|standard\|heavy]` | a preset (plain `--clean` is standard): light is derumble + gentle declick, standard adds a normal declick, heavy adds decrackle and 6 dB dehiss | see above; the step options below override it |
| `--derumble` | removes rumble below 20 Hz; kick and bass are untouched, in shape as well as level | Leadertape's own zero-phase high-pass (below) |
| `--declick [gentle\|normal\|strong]` | removes clicks: what the music either side can't explain, standing 28 / 20 / 14 times above its level, that doesn't start a new sound and isn't one of a row at even spacing | Leadertape's own (below) |
| `--decrackle [gentle\|normal\|strong]` | repairs crackle: the many small ticks between the clicks | Leadertape's own, targeted (see below) |
| `--dehiss [3–10]` | reduces surface noise and hiss by that many dB (default 6), however loud the record was recorded; under loud music it does little, as the hiss is under the music there. More than 6 can dull hats and cymbals, and make a fade sound underwater | Leadertape's own, with the hiss learned from every clean stretch of groove noise (each gap between tracks, the lead-in and the run-out); with none, ffmpeg `afftdn` with its built-in vinyl noise, at a level that isn't this record's |
| `--mono-bass [Hz]` | makes the bass mono below 100 Hz (or Hz); removes vertical rumble. Never in a preset | Leadertape's own zero-phase high-pass, on the side channel only (below) |
| `--loud [LUFS]` | raises each track towards −9.5 LUFS (or LUFS), with a true-peak limiter at −1 dBTP. Never turns a track down unless it's over the ceiling | Leadertape's own true-peak limiter; ffmpeg `alimiter` at 192 kHz only if it fails |
| `--max-limiting DB` | with `--loud`, at most this much limiting (default 4 dB); a track that would need more ends up quieter, and the report says so | |
| `--clean-tracks 1,3-5` | cleans only these tracks (by position in the recording), for sessions that mix clean and dirty records | |
| `--keep-removed` | saves what the cleanup took out of each track, in `removed/` next to the files, so you can hear it | |
| `--fix wow` | corrects the once-a-turn wow of an off-centre record, on the sides where it's deep enough to correct (±0.25% or more) and Leadertape is sure of it. In a rip's review, **Wow** in Cleanup, which can only be turned on for such a side | Leadertape's own measurement and resampler (below) |
| `--fix speed` | corrects the turntable's speed, as measured from the locked groove, when it ran 0.1% or more fast or slow. In a rip's review, **Turntable speed** in Cleanup, which can only be turned on then | Leadertape's own measurement and resampler (below) |
| `--speed RATIO` | corrects every track by this ratio instead, for a recording with no locked groove: 1.0042 for a turntable 0.42% fast | Leadertape's own resampler |

How it works:

- **Repair runs a track at a time, just before the track is made**: declick → decrackle → derumble → mono bass → dehiss. Each track is cleaned with 2 s of the recording either side of it, so it comes out as it would from cleaning the whole recording in one go. Dehiss learns the hiss from every clean stretch of groove noise (the lead-in, each gap, the run-out), as the earlier steps leave it. Only the tracks to be cleaned are cleaned, and the gaps between them aren't. Each result is a 32-bit float copy of the track, exactly in step with the original, so the split points still apply. It's checked for alignment before it's used. The cleaned tracks are kept until the run finishes, so a make that's stopped picks up where it left off. They need free disk space of about 1.4 GB per hour of stereo audio, in the cache folder.
- **Loudness runs per track**, when encoding: plain gain if the target fits under the ceiling, otherwise gain into the limiter.
- **The limiter is Leadertape's own, not a plugin.** It measures true peak by oversampling 4x, looks 12 ms ahead, and only ever turns the audio down, by no more than each peak needs. The gain moves smoothly (a short hold, then a 60 ms release), so it rides the music rather than clipping it: a steady bass note pushed into it comes out turned down, not distorted. Afterwards it checks its own output and corrects any peak still over, so it holds −1 dBTP by ffmpeg's meter. It's in `limiter.py`, and takes 2–4 s per minute of audio.
- **The report gets a "Cleanup and volume" section.** It shows the chain, and for each track:
  - how much was removed;
  - short repairs a minute, and how many land on drum hits (many suggests the declick setting is catching hats or claps);
  - the change at 8–16 kHz (dulling) and at 40–60 Hz (should be none);
  - loudness before and after, gain, limiting, and the true peak of the MP3 (or, with no MP3, of the first format made).

  It warns when any of these looks wrong, and when dehiss took more out of a track above 1 kHz than plain groove noise gives anywhere on the record, which can't all be hiss. The notes say how many stretches of groove noise dehiss learned from (one that isn't plain hiss, such as a note still dying away, is left out) and how far it turned the hiss down.
- **Declick only touches clicks.** A vinyl click is a short pulse added to the music, a fraction of a millisecond on a clean record, often in one channel only. Each 20 ms of each channel is modelled as an autoregressive process, as decrackle does, and each sample is compared with what the samples before it and the samples after it both predict. A click stands far above that measure's level just before and after it: 20x at gentle, 14x at normal, 10x at strong. Each channel is judged on its own, and the other channel is repaired too only when the click shows there as well. It keeps off the music with decrackle's two tests: about 5 ms either side of the start of any new sound is left alone, so a kick keeps its beater, and a spike that's one of a row at even spacing (1 to 50 ms apart) is a buzzy or gritty synth's edge, where dust falls at random. A big pop with no sharp edge is half predicted by the music's model, so a spike whose treble stands far over the treble around it (80 times at normal) is a click too. A rough synth's biggest edges can stand well over its others, so declick counts the others in the row from a lower level than decrackle does, and from up to 20 dB smaller. A dusty stretch with dozens of clicks a second is repaired as any other.

  The repair doesn't cut the click out and rebuild a stretch, which costs as much as the click when the stretch is wider than the click. In a window of about 1 ms around it, the audio is split into music, which has to fit the model taken from either side, and a click, which has to be sparse: each sample is let go only as far as the click is in it. Where the click part comes out under twice the music's own unpredictable level, the sample is left as it was, and so is every sample outside the windows. Then it runs once more, as the largest clicks hide smaller ones from the model. Its sizes are all times, so it works the same at 44.1, 48 or 96 kHz, and its blocks are counted from the start of the recording, so a track, a preview and the whole recording come out the same. It takes about 2 s per minute of audio at gentle, 3 at normal and 5 at strong, more on a dirtier record.

  **A click marked by hand** is the biggest one in the stretch looked in, by the same two measures, without the tests that keep declick off the music: one at the start of a sound or one of a row is marked on purpose. It counts only at 8 times its level or more, so a mark on music with nothing in it finds nothing. It's repaired by the same split, in its own window, before the rest of the cleanup; a stretch with marks in it is cleaned again only when they change. A pop on a kick's attack, which declick leaves, comes down 13 to 25 dB (5 dB at the very start of the hit), and the kick's first millisecond barely changes.

  ffmpeg's `adeclick` isn't used. On a techno record, at every setting that removed anything, nearly all of what it removed was kick and hat transients. A hard cut in the music (a note or a gated sound stopping dead mid-wave) looks like a click to it, so listen to the removed files. If they're on the beat, use a gentler level.
- **Decrackle only touches crackle.** Crackle is too quiet for declick's test: a tick is often below the music's level, and only stands out because the music can't explain it. So each 20 ms of music is modelled as an autoregressive process (each sample predicted from the 0.67 ms before it), and a sample counts as crackle when its prediction error stands far above the error's level just before and just after it: 7x at gentle, 5.5x at normal, 4.5x at strong. A hat raises that level for its whole length, so a hat isn't crackle, and about 5 ms either side of the start of any new sound is left alone, so a kick keeps its attack. The start of a sound is found from medians, which ticks barely move, so even ticks a millisecond apart on a dirty record aren't taken for one. Only the flagged samples, at most 1 ms at a time, are rebuilt (least-squares autoregressive interpolation), and every other sample is left exactly as it was. Its sizes are all times, so it works the same at 44.1, 48 or 96 kHz. A buzzy synth (a saw or square wave) is the one kind of music it can't tell from crackle by level: every edge of its wave is as much a surprise as a tick. But a synth's edges come at even spacing, and crackle comes at random, so a spike is left alone when three more that stand out as much, each within 6 dB of its size, sit at equal spacing with it, 1 to 25 ms apart. Crackle lines up like that by chance now and then, so a few ticks are left in. What it can't see: a wave below 40 Hz, a note shorter than four cycles, one that swells or fades by more than 6 dB within four cycles, and a glide fast enough to move its edges more than 60 µs from one cycle to the next. Those can still lose some of their highs; other music keeps them. A rough synth, gritty or uneven from one cycle to the next, has many edges that test misses, but where one plays, many of the spikes line up, where crackle's do only now and then. So wherever at least 3 in 10 of the spikes within a quarter of a second line up like that, a synth is playing, and decrackle leaves that stretch alone, crackle and all. It takes about 1 s per minute of audio.
- **The rumble filter doesn't shift the bass in time.** An ordinary steep high-pass (such as ffmpeg's `asubcut`) delays the bass more the lower it goes (about 6 ms at 60 Hz, 28 ms at 30 Hz), which reshapes the kick and lifts peaks a mastering limiter had flattened: by 1–3 dB on the records tried. Leadertape's is zero-phase instead: a symmetric filter a second long, −3 dB at 20 Hz and 48 dB/octave below, which leaves 25 Hz and up as it was and raised those peaks by 0.2 dB at most. Its one cost is a little ringing before a sudden sound, only at the frequencies it removes.
- **Mono bass doesn't shift the side in time.** It takes the low end out of the side channel (left minus right) with the same kind of filter as the rumble filter: zero-phase, a second long, −6 dB at the cutoff and 24 dB/octave below. The mid (left plus right) comes through exactly as it was. An ordinary high-pass on the side, which it used to be, shifts the side's phase against the mid well above the cutoff (by 87° at twice it), which smears where the bass and low mids sit between the speakers. Its one cost is the rumble filter's, at a higher frequency: a little ringing in the side just before a sudden off-centre sound, around and below the cutoff, for about 10 ms at 100 Hz and 3 ms at 300 Hz.
- **Off-centre wow is measured from the music and undone by resampling.** A record whose hole isn't at the centre of its grooves speeds up for half of each turn and slows down for the other, so held notes rise and fall in pitch once a turn (0.56 times a second at 33⅓, 0.75 at 45), more towards the label. Each side's wow is measured from the pitch drift of the music's partials: each held partial is followed for a quarter of a second, a turn-locked curve (once and twice a turn, its depth and phase allowed to change slowly along the side) is fitted to that drift by least squares, and the lap rate is the one near 33⅓ or 45 that the drift fits best, which also tells which speed the side was played at. It's then measured again on the side as corrected, and what's left is added. It's trusted only when the fit at the lap rate stands well above the rates around it, each track on the side agrees with the side's curve (music can't line up across a track change; a record does), and the depth doesn't fall towards the label or leap. To be corrected, the fit also has to be 2.5 times the best at any rate around the lap's that no turntable turns at: some music's own pitch moves at every rate, and so at the lap's too. A side whose tracks' beats all repeat once a turn (a bar of 4/4 at 133⅓ BPM is one turn at 33⅓) can't be told from wow, and isn't trusted. Drums alone give no reading. Corrected, each track of the side is resampled through the curve (a 64-tap windowed sinc, each sample's place worked out from the curve), after the cleanup and before the EQ, so the cleanup and the split points stay in the recording's time. Each track still starts where it was split. The report says how much wow was left, measured again on the tracks as made. Measuring takes about 0.2 s a minute of the recording, and correcting about 1 s a minute of 48 kHz stereo.
- **The turntable's speed is measured from the locked groove.** At the end of a side the needle goes round the same closed circle once a turn, so what it hears there repeats once a turn, and the time between repeats is the platter's lap: 1.8 s at 33⅓, 1.3333 s at 45. The stretch after each side's last track, up to the needle lift, is read at the recording's own rate and high-passed at 1 kHz (mains hum fits a turn exactly, and would otherwise be timed instead). A real groove's noise doesn't repeat from turn to turn, but its clicks do: the lap is found roughly from the clicks' envelope (not when it also repeats a half, third or quarter of a turn on: that's a beat), then each sharp click is matched with the same click one and more turns later, to a fraction of a sample, and the lap is the median the pairs agree on, a pair over k turns counting k times. A click that rings on, like a drum hit, isn't timed. Where there are no clicks, 50 ms stretches of the noise are matched instead, if the noise repeats over most of the turn. It takes 8 s of locked groove, at least 4 pairs agreeing within 0.05%, and the same answer when the search starts 7 ms either side; otherwise there's no reading, rather than a wrong one. The speed is the lap it should be over the lap it was (1.004 is 0.4% fast). A 45 played at 33⅓ has a 1.8 s lap too: that's the wrong-speed check's to say. Corrected, each track is slowed or sped up by the reading as it's made, with the same resampler as the wow (both at once, when both are on), so pitch and length change together, as they did on the turntable; the fades and lengths shown change with it, and `splits.json` says by how much. When the sides' readings agree within 0.05%, every track takes their median, a side with no locked groove too; when they don't, each side takes its own. Review plays the recording as it is.
- **The settings are starting points**, from documentation, synthetic tests and one clean record, not from listening. Before trusting a preset, run it on a genuinely dirty record with `--keep-removed` and listen to the `removed/` files: you should hear clicks and noise, not drums. The values are at the top of `src/leadertape/sound/cleanup/clean.py`.

## How it works

1. **Tracklist.** The text is read by Leadertape itself, leniently (see [The tracklist](#the-tracklist)). If it can't be read, it says what's missing (which line has no artist, whether a lone line is the artist or the album) rather than guessing.
2. **Release.** A link is read directly. Otherwise the artist and album are looked up, first match wins:
   1. **Discogs**, with Leadertape's key (the Mac app) or a token (see Setup). It gives tracklists with A1/B2 positions, label and catalogue number, styles and artwork. It picks the vinyl release whose tracklist has every recorded title, and the earliest pressing when there are several.
   2. **MusicBrainz** (see [MusicBrainz](#musicbrainz)), the same way: the vinyl release whose tracklist has every recorded title, the earliest when there are several, with its positions, lengths, label and catalogue number, tags, and its cover from the Cover Art Archive.

   Many Discogs vinyl releases have no lengths, or only some. Then the same pressing is looked for on MusicBrainz, by the barcode (or, without one, the label and catalogue number together), and only if exactly one vinyl release is found, with as many tracks, at the same positions (or numbered 1, 2, 3… in the same order, as MusicBrainz has many vinyl releases) and with matching titles, are its lengths taken: only the lengths (and its cover, if Discogs has none). The report says where they came from. A release found nowhere is tagged from the tracklist alone, and the report says to paste its link. Anything given in the tracklist (album name, year, label, genre, cover) wins over what the catalog says.
3. **Which tracks are on the recording.** A link or a pasted Discogs page is the whole release, and a recording often has only some of it. Leadertape works out which tracks were recorded from the audio, by their lengths: of all the ways to lay the release's tracks end to end, in its order, over the recording's quiet points, it picks the one whose lengths fit best, so a quiet breakdown inside a track isn't taken for a gap.

   A track it's unsure about (two tracks of nearly the same length, say) is named in the report and on the review page. A release with nothing to go by (no lengths) keeps every track, and a note in the report says so. A list you typed is taken as what you recorded, in its order. `Tracks: A1, B2` under a link says which you recorded, too.
4. **Split points.** For each track, the script looks for the quietest stretch near where its start plus its release length lands. That copes with any gap length, including side changes. If a length is unknown (Discogs often has none for vinyl), it uses the clearest gaps in the whole recording instead. It trims silence at each end and leaves 200 ms, which fades in before the music and out after it, so a track never starts or stops on a jump in the noise. A raw rip's lead-in groove (the hiss between the needle drop and the music) and run-out groove are left out of the first and last tracks, and of the tracks either side of a side change. A side change is told from an ordinary gap by the needle being off the record: part of the gap is at least 25 dB quieter than the groove's noise beside it. There, the run-out groove and the needle lift are left out of the track before, and the needle drop and the lead-in groove out of the track after. So is a sound of up to 4 s that's followed by a second or more of only the groove's noise before the music, such as the low rumble of the arm settling after the needle drop. Music is told from it by staying loud for longer than that. A fade into silence, with no run-out recorded, keeps its tail.

   The record's own noises don't count as music, so crackle in a gap or a lead-in isn't taken for the start or end of a track. Where tracks start and end is measured on a level that leaves them out. That's only for finding the split points: the files made aren't changed by it, and it works without cleanup.
   - **rumble**, the low wobble from the tonearm and the record's warps (often 8–15 Hz, and in a lead-in groove often louder than everything else), is filtered out below 25 Hz;
   - **clicks**, a millisecond or two each, are bridged over and don't count, however loud or close together;
   - **pops**, up to 150 ms long: a short sound on its own is passed over, whether it's in a gap or just before the downbeat. A run of them, each within 0.75 s of the last, is music, so a hi-hat intro still starts on its first hit. The needle drop's thump is passed over too;
   - **crackle** comes and goes, so sound has to be well above what it reaches in that gap, not just above its average.

   A fade-out's end is measured above 250 Hz. The groove's noise is mostly rumble below that, so a fade's last vocal or cymbal is still heard over the hiss after it has sunk under the rumble. The track ends where that level stops falling: within 2 dB of the lowest it gets over the next second, and at most 5 s later. A track that stops instead of fading ends where it did before.

   It flags, for you to check:
   - track changes with no real gap, where tracks may run together;
   - track changes with a rival quiet point nearby;
   - tracks whose length is far off the release's.
5. **Recording level.** The recording is read once more at its own sample rate, on every channel, to check the level it was recorded at (the analysis copy is too smoothed to show it). It flags, for you to check:
   - **each track that's clipped**, with how many times and where it first happens. A converter driven too hard cuts the waveform's peaks flat at its highest value, so samples pile up there; a peak that isn't clipped thins out towards its top instead (there are always more samples just under it than at it). So the recording's highest value counts as a ceiling only when at least as many samples sit at it as in the band 0.01 dB under it. That finds clipping down to 0.01 dB over, at any sample rate and bit depth, and also in a clipped recording turned down afterwards, but not in loud bass that nearly reaches the top, a recording normalised to 0 dBFS, or one loud click. Clipping outside the tracks (a needle drop, say) isn't counted. Clipping can't be undone: listen, and record the side again with the level lower if you hear it;
   - **a recording that's too quiet**: when even the loudest track's music peaks under −30 dBFS (−18 dBFS for a 16-bit or lossy file). Every track is turned up to peak at −1 dBFS, which turns up the audio interface's own noise (and a 16-bit file's) too; at these levels it comes within about 10 dB of a record's surface noise, so there's audibly more hiss. How loud the music gets is measured on 10 ms peaks, each the median of the 50 ms around it, so clicks don't count however many there are. Under −40 dBFS it also says the turntable may be plugged in without a phono preamp.

   The thresholds are at the top of `src/leadertape/sound/levels.py`.

   The same read, and the gaps between tracks, show problems with the turntable and what recorded it, to put right before ripping more. They're flagged too:
   - **mains hum**, most often a turntable's ground wire left unconnected: a 50 or 60 Hz tone and its harmonics between the tracks. It's found as narrow peaks at least 10 dB above the groove's noise either side of them, at two or more of the harmonics, and only said when it's at least a quarter of what's heard in the gaps and within 75 dB of the music's peaks. The cleanup doesn't take hum out;
   - **the wrong speed**: the music 35% longer than the release says (a 45 played at 33⅓) or 26% shorter (the other way round), within 5%. The track changes are found from the release's lengths, so they can't be trusted then. It goes by the tracks found on the recording, so for a whole release, where the recording decides which tracks are on it, it can miss it;
   - **channel faults**: a channel 20 dB or more quieter than the other (not connected), one 1.5 dB or more quieter on every track (two input gains set differently, or the cartridge), and one wired the wrong way round, told from the bass between 40 and 200 Hz, which a record has in the middle: the two channels' bass correlating at −0.5 or less;
   - **dropouts**: the music cutting to digital silence on every channel for 1 ms or more. A record's noise never stops, so that's the computer or the audio interface missing audio while recording;
   - **an off-centre record**: each side's once-a-turn wow (see [Cleaning up dirty vinyl](#cleaning-up-dirty-vinyl)), in the notes whenever it's measured, and to check when it's ±0.5% (about ±8.6 cents) or deeper. From ±0.25% the notes say it can be corrected. A side is the tracks with the same letter (A1, A2), or, without positions, the tracks between gaps of 8 s or more;
   - **a turntable a little fast or slow**: its speed, from the locked groove after each side (see [Cleaning up dirty vinyl](#cleaning-up-dirty-vinyl)), in the notes whenever it's measured, and to check when it's 0.1% or more off (1.7 cents; a 128 BPM track reads 128.13). Let the needle ride the locked groove for 15 seconds or so before lifting it. With no reading, when every track comes out longer (or shorter) than the release says, the note says so.

   Those thresholds are at the top of `src/leadertape/capture/rig.py`.
6. **Genre.** One broad genre per release, such as House, Techno, Electro or UK Garage, from a table in `src/leadertape/catalogs/genres.py` that maps a release's Discogs styles and genres, MusicBrainz tags or Bandcamp tags (or your `Style:` line) onto broad ones: Deep House, Tech House and Italo House are House; Dub Techno and Minimal are Techno. The genre named most often wins, and on a tie, the first named. A `Genre:` line wins outright. Edit the table to change how styles map.
7. **Cleanup and volume (only when asked for).** See [Cleaning up dirty vinyl](#cleaning-up-dirty-vinyl).
8. **Encode and tag.** Each track gets a gain that brings its peak to −1 dBFS (or none: see [Level](#level)), worked out once, and is encoded to each format asked for with it. (The EQ, the cleanup and a limiter are applied once too, in floating point, and each format is encoded from that.) An MP3 is encoded at 320 kbps (or V0) at the recording's sample rate, or, as an MP3 can't go above 48 kHz, at 44.1 kHz from 88.2 or 176.4 kHz and at 48 kHz from 96 or 192 kHz (and at 44.1 or 48 kHz from a rate under 32 kHz, which an MP3 can only have at up to 160 kbps). The MP3's true peak (including peaks between samples, measured by EBU R128) is checked, and the MP3 is encoded again quieter if it's at or above −0.1 dBTP; the lossless files are left as rendered, since encoding them makes no new peaks. Tags written, in each format's own kind of tag: title, artist, album artist, album, track n/total (the release's own numbering), year, genre and cover. A catalog's cover is cropped to its middle square and brought down to 1400×1400 if it's bigger; a smaller one keeps its size, as scaling it up adds bytes to every file and no detail. A cover you choose (see [A rip, step by step](#a-rip-step-by-step)) or name with an `Art:` file is tagged as it is: not cropped, resized or encoded again.
9. **Report.** It lists:
   - track changes it's unsure of, and tracks it's unsure were recorded;
   - tracks that look cut off (much shorter than the release and stopping abruptly);
   - tracks that are clipped or drop out, and a recording that's too quiet;
   - hum, the wrong speed, faults in the channels, and an off-centre record;
   - tracks on each release that weren't recorded;
   - anything it read loosely, such as a misspelt `Albm:` line;
   - when cleanup or loudness ran, what each step did to each track.

   The recording is checksummed before and after, and never modified.

## Limits

- **Tracks that run together:** with known lengths these split well. Without lengths, a silent breakdown inside a track looks just like a gap, so the split is reported as uncertain rather than guessed.
- **Which tracks were recorded** is only as good as the lengths: they usually settle it, but two tracks of nearly the same length can't be told apart. Those are flagged, and a typed list or `Tracks:` line settles it.
- **Dehiss turns the hiss down and leaves the music.** A record's hiss is the sound of its two groove walls, independent of each other, so it works in mid and side: each carries half the hiss, while the music is mostly in the mid. The hiss is measured at every frequency from the stretch of groove noise, leaving out any leftover click there. In each 21 ms window, each frequency is judged music or hiss from its level against the hiss, smoothed over a few windows and over a width that grows with frequency, then judged again more sharply from what that let through. What's judged hiss is turned down by exactly the dB asked for and no further, so what's left is the same hiss, quieter, rather than isolated blips. The hiss changes along a side, louder in the treble at the outer edge, where the groove passes the stylus faster, so each moment gets a blend, in dB, of the stretch before it and the one after it on the same side. Never across a side change (where the needle was off the record): a side with no stretch of its own uses the longest. Nothing below 300 Hz is touched (that's rumble, for derumble and mono bass), and all of it is from 1 kHz up. Its windows are set in time and counted from the start of the recording, so 44.1, 48 and 96 kHz behave alike, and a track, a preview and the whole recording come out the same. It takes about 2 s per minute of stereo audio. Under loud music it can do little, as the hiss is under the music there: it earns its keep in fades, tails, breakdowns and gaps. How much is too much was set by ear, blind, at 6, 8, 10 and 12 dB on eight stretches of dance records: where any difference was heard (hats in a quiet intro, two long fades into the run-out), 6 dB was best and 8 next every time, and 10 and 12 last, alike; elsewhere all four sounded the same. Even 6 takes a little of the music where the hats sit just over the hiss. So 6 dB is the default, and 10 the most. An orchestral record, at 4, 6, 8 and 10 dB, agreed: nothing was wrong at 4 or 6 in any of nine stretches, 8 and 10 were each too strong in four, and 10 may have taken some music in another. Solo piano, where hiss reduction may be heard most, hasn't been tried yet.
- **A recording made out of the release's order** can't be told from the audio: with a link, the tracks are taken in the release's order. Type the tracklist in the order you recorded it instead (a `Tracks:` line under a link says which you recorded, but keeps the release's order).
- **Discogs pages change.** The pasted-page reader goes by the page as it is in 2026; if Discogs changes its layout and a paste stops reading, the link always works.
- **Recording with loud hum:** when the hum is as loud as the groove's own noise, the recorder can't tell the needle up from the groove, so gaps between tracks read as Needle up. Music, clipping and the rest of the advice are still found, and the hum is said.
- **Recording advice can't be fixed afterwards yet:** clipping, a dead channel or missed audio mean recording the side again.
- **Only decrackle, dehiss and the limiter have been checked by ear so far**: decrackle and the limiter each on one real record, dehiss on five, blind against the filter it replaced, with how much is too much heard on one more. Declick's levels are being set by ear. The loudness target is still a starting point; see the last point under Cleaning up dirty vinyl.

## From source: the command line and the page in a browser

Leadertape began as a command line and a page in the browser, and runs that way from its source, on any Mac (Apple silicon or Intel). It's the same Leadertape: the app runs it inside a window of its own.

### Quick start

On a Mac with nothing set up yet:

```
brew install python@3.13 ffmpeg node
git clone https://github.com/mygoodgomez/leadertape.git
cd leadertape
"$(brew --prefix)/bin/python3.13" -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/leadertape serve
```

The last line starts the web app at http://127.0.0.1:8765/: open that in the browser (a tab left open reconnects by itself when Leadertape starts again). Ctrl-C stops it. The lines before it are needed once. After that, from the `leadertape` folder:

```
.venv/bin/leadertape serve     # the web app
.venv/bin/leadertape           # a rip from the command line
```

To type just `leadertape`, link it onto your PATH (see [Setup](#setup)).

### Setup

Requires macOS (Apple silicon or Intel) and:

- Python 3.11 to 3.13. macOS's own `python3` is 3.9, which is too old, and Homebrew's plain `python` may be newer than Leadertape is tested on, so install 3.13 by name: `brew install python@3.13`.
- `ffmpeg`: `brew install ffmpeg`.
- Node.js 20.19 or newer, to build the web app's page: `brew install node`.

The commands are in [Quick start](#quick-start).

Installing builds the web page too. After pulling changes, `leadertape serve` rebuilds it if it's out of date. Without Node.js everything else still works, and the page says what to install.

To check the setup, run the tests: `.venv/bin/playwright install webkit` once (for the browser test), then `.venv/bin/pytest`. They go nowhere online. They run in parallel, one worker for each core; `.venv/bin/pytest -n 0` runs them one at a time.

Nothing moves between computers with the repo:
- your rips and settings (`data/` in the repo, which git ignores);
- the cache of analyses and MusicBrainz's answers, and the slices you listen to while reviewing (`data/cache/`);
- the Discogs token (`.env`).

Installed with pip rather than run from a clone, Leadertape keeps those where the app does (see [Where it keeps things](#where-it-keeps-things)). `LEADERTAPE_HOME`, `LEADERTAPE_ENV` and `LEADERTAPE_CACHE` move each of them.

Every cleanup step and the limiter are Leadertape's own or ffmpeg's: no plugins are needed.

Then run `.venv/bin/leadertape`. Or link it onto your PATH: `ln -s "$PWD/.venv/bin/leadertape" ~/.local/bin/leadertape`.

### Discogs token

Needed from source, for Discogs links and lookups. Discogs' API answers only calls signed with a key: reading a link, looking a release up by its artist and album, and getting its cover. The Mac app carries Leadertape's own key, so it needs nothing more. Run from source, there's no such key (it's never in the repo), so Discogs needs a personal access token of your own. It's free:

1. Go to [discogs.com/settings/developers](https://www.discogs.com/settings/developers) and choose **Generate new token**.
2. Save it, either:
   - in Settings in the web app, which writes it to `.env` in the repo (git ignores it; installed, `~/Library/Application Support/Leadertape/.env`), or
   - yourself, as a line `DISCOGS_TOKEN=your-token` in `.env`, or in the `DISCOGS_TOKEN` environment variable.

Without a token, a Discogs link can't be read: paste the release's Discogs page instead (see [The tracklist](#the-tracklist)), and give a cover with `Art:` if you want one.

### Usage

1. Put the recording (`.aif`, `.wav`, `.flac` or `.mp3`) and the tracklist (`.txt`) in `recordings/`, or give their paths. A lossless recording is best: an MP3 recording is decoded and encoded to MP3 again, which loses a little more (and making lossless files from it gains nothing).
2. Run `leadertape` (add cleanup options for a dirty record).
3. Collect the files from `output/Artist - Album/` and read the `Leadertape report.md` there.

```
leadertape [recording.aif] [tracklist.txt | release link] [--tracklist FILE | -] [--start TIME] [--dry-run]
         [--folder DIR] [--out DIR] [--refresh] [--no-notify] [output options: see What's made]
         [cleanup options: see Cleaning up dirty vinyl]
```

- The recording, the tracklist file and a link can be given in any order. A link alone is the whole release; with a `.txt` as well, it's that file's release.
- `--tracklist FILE`: the tracklist file. `--tracklist -` reads it from standard input, so a page you've copied goes straight in: `pbpaste | leadertape --tracklist -`.
- `--folder DIR`: where to look for the newest recording and tracklist, instead of the Recordings folder.
- `--out DIR`: where the `Artist - Album` folder (or the one `--folder-name` names) goes, instead of the folder for processed files. See [The two folders](#the-two-folders).
- `--start 0:09:322`: ignore everything before this point, such as a false start. It accepts `m:ss:mmm` (as Ableton shows it), `m:ss.mmm` or seconds.
- `--dry-run`: find the tracks and print the plan, including any cleanup chain, without encoding anything.
- `--refresh`: redo the analysis instead of using the cache. The cache is in `data/cache/` in the repo (`~/Library/Caches/Leadertape/` if installed, or `$LEADERTAPE_CACHE`), keyed by the recording's checksum.

Running it again on the same recording overwrites the files it made before, with the same names. Files made before under other names or formats are left as they are.

### The two folders

Leadertape keeps its own things (the rips, its settings, its cache) out of your way (see [Setup](#setup)). Two folders are yours:

| | From a clone | Installed |
|---|---|---|
| **Recordings**: what **Record** records, and copies of the files dropped on the page in a browser | `recordings/` in the repo | `~/Music/Leadertape/Raw Recordings/` |
| **Processed files**: a folder for each rip's files | `output/` in the repo | `~/Music/Leadertape/Processed Rips/` |

Each can be another folder: type its path (`~/Music/…`, or `/Volumes/…` for another disk) in **Settings › Files & Output** (in the app, **Change…**); emptied, a field goes back to the folder above. The command line goes by them too, and `--folder` and `--out` set them for one run. If a folder isn't there it's made (unless it's on a disk that isn't connected: then they say to connect it), and if it can't be written to, **Record** and **Make MP3s** say so before they start. Choosing another folder moves nothing: a rip goes on reading its recording where it is, the next recording goes in the new folder, and files are made in the folder that's set when you make them.

A file put in the Recordings folder by hand is left alone; nothing in it becomes a rip by itself. Recordings made before there was one, in the `to-process/` folder, stay there, and their rips go on reading them.

### The page in a browser

```
leadertape serve            # at http://127.0.0.1:8765/
```

The same rips, in the browser. A file chosen with **Choose a file** or dropped on the page is copied into the Recordings folder (the app uses it where it is). Notifications are sent through `osascript`, so in System Settings › Notifications they're listed under Script Editor. Settings are kept in `data/settings.json`.

Options: `--port`, `--folder`, `--out`, `--open` (open the page in the browser), `--no-notify` (no notifications until it starts again, whatever Settings says), and:

- `--fake-input FILE`, for trying recording without a turntable, records a recording you already have, played in real time, from a pretend interface (`--fake-input none`: no interface at all). It isn't listed in `--help`.
- `--fake-host` shows the page as the Mac app does (`docs/mac-app.md`), with a pretend app in place of the real one, so what only the app shows can be seen in a browser: room for the window's buttons, the app's switches and version in **Settings**, **Change…** beside each folder under **Files & Output**, **Choose a file** on New rip asking the app (the path typed in is a rip of that file, where it is), and **Locate…** on a rip whose recording has moved. Every message the page sends the app is kept in `window.leadertapeHostCalls`; a folder or file the app would ask for with the Mac's panel is typed into a box instead; `window.leadertapeHost.answers.notifications = "denied"` pretends macOS doesn't let Leadertape notify; and `window.leadertapeHost.send(name, detail)`, from the browser's console, sends the page what the app would (`navigate`, `toggleSidebar`, `undo`, `window`, `showInFinder`). It isn't listed in `--help` either.

It listens on 127.0.0.1 only, so it can't be reached from another computer. Pages from other websites can't use it either: it only answers to `localhost` and `127.0.0.1`, and anything that changes something needs a token that only its own page has. Rips are kept in `data/jobs/` in the repo.

## Building the Mac app

On a Mac with Apple silicon, the Command Line Tools (or Xcode 26 or later, for its icon's Liquid Glass) and Node.js:

```
mac/build.sh               # makes dist/Leadertape.app
open dist/Leadertape.app
mac/check.sh               # builds it for checks, launches it on a pretend interface, records with it and quits it
```

There's nothing else to install. Python (from python-build-standalone), Leadertape's dependencies, the sources of ffmpeg and what it's built with, and the tools that build them are downloaded into `mac/.cache`, each checked against the checksum written in the scripts or in `mac/requirements.lock`. The first build takes a few minutes, as ffmpeg is built from source; after that it's under a minute. After changing a dependency in `pyproject.toml`, `mac/build.sh lock` writes the lock again, at the versions in `.venv`.

The app is signed ad hoc unless `LEADERTAPE_SIGN_IDENTITY` names a signing identity, so macOS asks for the microphone again after each build. It keeps its rips where an installed Leadertape does (see [Where it keeps things](#where-it-keeps-things)), not in this checkout's `data/`, and writes what it does to `~/Library/Logs/Leadertape/` (`shell.log`, and the engine's own `engine.log`, each started afresh at 5 MB). If its engine doesn't start, or stops, the window says so, with the end of `engine.log`, "Try again" and "Show the log".

`mac/install.sh` builds it signed with your certificate and puts it in Applications; `mac/release.sh` makes the disk image, notarised, and the update feed's entry, which `site/publish-feed.sh` publishes at leadertape.app (see `site/README.md`). `docs/mac-app.md` says how the app is put together, and why; `docs/releasing.md`, how a release is made and kept up.

## Code layout

The pipeline runs in two halves. `pipeline.analyse` reads the tracklist, finds the release and the split points, and returns a `Plan` (`rip/plan.py`) that can be saved as JSON and edited: a split moved, a tag corrected, the cleanup changed. It's saved in four parts: what was measured, what the person decided, what's derived from those two, and what the last make did. `pipeline.render` cleans, encodes and tags from that plan. The CLI runs both back to back; the web app shows the plan for review in between.

- `mac/`: the Mac app (see [Building the Mac app](#building-the-mac-app)). `Sources/Leadertape/`: the shell, in Swift, a Swift package with no Xcode project (`main.swift` says which file does what). `build.sh`: makes the app; `build-ffmpeg.sh`: its ffmpeg and ffprobe, and the libraries they share; `requirements.lock`: the very files of Leadertape's dependencies the app has (`build.sh lock` makes it); `Info.plist.in`; `icon/`: the app's icon, `Leadertape.icon` (an Icon Composer document: open it in Icon Composer, or edit its SVGs and `icon.json`), and `make.sh`, which makes the icon from it on each build, with Liquid Glass when Xcode 26 or later is there and flat when it isn't (run `mac/icon/make.sh` and look at the previews it made in `mac/build/icon/previews`); `licences/`: licence texts the packages don't carry themselves. `check.sh`: the app, launched and recorded with.
- `src/leadertape/`: the engine, in packages, with what they all share beside them.
  - `rip/`: a rip, from its recording to its files.
    - `pipeline.py`: running an ID (`analyse`) and a make (`render`): the order of the steps, what each is told, and how far a make has got. The steps themselves:
      - `release_info.py`: the release for a tracklist (`find_releases`): read from its link, or looked up in the catalogs, or made from the tracklist itself. It needs nothing of the recording.
      - `recording_cache.py`: what's worked out from a recording once and kept: its checksum, its analysis copy (mono, 8 kHz), its waveform's peaks and its level scan. If two ask for the copy at once, it's made once: the locks are here.
      - `checking.py`: the checks of the recording (with `sound/levels.py` and `capture/rig.py`), and each side's wow and speed measured (with `sound/wow.py` and `sound/speed.py`).
      - `encoding.py`: one track's files: the wow and speed corrected, the EQ, the level or the loudness, each format encoded, and tagged.
    - `waveform.py`: the waveform as the page draws it, and a made file's peaks and its play button's meter.
    - `fitting.py`: the release picked, checked against the recording (`recorded.fit`) before ID tracks.
    - `recorded.py`: which of a release's tracks are on the recording, from their lengths.
    - `preview.py`: a stretch of up to 60 s as original, cleaned or removed, at the gain the files will get. Only that stretch is processed, so a preview takes about a second.
    - `migrate.py`: upgrades for what's saved: a rip's `plan.json` and `job.json`, and `settings.json`. Each carries a format version. Changing a format means bumping its version, adding an upgrade function, and adding an example of the new format to `tests/fixtures/`, which the tests load. An upgrade has its own copy of the values and words it writes, and nothing of the engine's, so a change to the cleanup can't change it. One from a newer version (`migrate.Newer`), or a rip from before 0.5.0, the first release (`migrate.Older`), is refused and left as it is.
    - `output.py`: what's made: the formats, bit depth, rate and level (`OutputSpec`), and the file and folder name templates.
    - `tagging.py`: the tags, written by one function per kind of file (ID3 in MP3, AIFF and WAV; Vorbis comments in FLAC; MP4 atoms in ALAC).
    - `art.py`: covers: which image a release is tagged with, a catalog's made square, and any other image made into a JPEG or PNG.
    - `archive.py`: `--archive`: the cue sheet and splits beside the recording.
    - `reporting.py`: the report, gathered once as data (`gather`) and written out as Markdown (`render_report`) for the file and the CLI, or sent as it is to the page, so the two can't say different things.
    - `sound_code.py`: the way in to the modules that work on the sound (`sound/`, `capture/rig.py` and the rip's own) for what's loaded without them (a plan, the server, the command line), which import them from it inside the functions that work on the sound. So a rip is read, shown and converted without loading them, and the server starts without them: `serve` loads them in the background once it has answered.
  - `sound/`: the sound itself. It imports nothing from the other packages, and `tests/test_packages.py` holds it to that.
    - `audio.py`: what ffmpeg does: reading a recording, measuring a file's peak and loudness, and encoding.
    - `sound_types.py`: what's asked of the cleanup, the EQ and the loudness, and what's found in a recording, as plain types that need neither numpy nor scipy; the modules that work on the sound export them too.
    - `track_edges.py`: where each track starts and ends, from the recording's level.
    - `levels.py`: the recording level: clipped tracks, and a recording that's too quiet. Its read of the recording also gathers what `rig.py` needs.
    - `wow.py`: off-centre wow: each side's measured from the music, the time map it's corrected through, and Leadertape's resampler.
    - `speed.py`: the turntable's speed, measured from the locked groove after each side.
    - `wavfile.py`: the recording's 24-bit WAV, with its header kept up to date as it grows, RF64 past 4 GB, and the repair of one left unfinished.
    - `cleanup/`: what the cleanup and the loudness do to the sound, none of which the page sees.
      - `clean.py`: the cleanup steps. `plan_chain` turns the settings into stages; the analysis and a plan's `set_cleanup` both use it.
      - `clicks.py`: declick's own click repair, and the clicks marked by hand.
      - `crackle.py`: decrackle's targeted crackle repair.
      - `hiss.py`: dehiss, learned from a stretch of plain groove noise.
      - `limiter.py`: the true-peak limiter `--loud` uses.
  - `catalogs/`: finding what a record is.
    - `tracklist.py`: reads the tracklist text (Leadertape's format, links, pasted pages, typed lists) into blocks of rows, or says what it needs.
    - `links.py`: which site a release link is for, and what Leadertape says about it.
    - `services.py`: what the analysis asks the outside world: the catalogs that know releases (Discogs with Leadertape's key or a token, then MusicBrainz, searched in order; Bandcamp only reads links), and the same pressing in another catalog, for a release missing lengths. `analyse` is given these rather than calling them itself, so adding a catalog is one class.
    - `discogs.py`, `musicbrainz.py`: the two catalogs' APIs. `musicbrainz.py` keeps to MusicBrainz's once a second, and keeps its answers in the cache. A search from the release info box asks each once, for 5 or 8 s at most, and doesn't wait for a limit: Discogs at its limit is let be for a minute, and a MusicBrainz search that can't have its turn within 1.5 s (ID tracks on another rip shares it) goes without.
    - `search.py`: the search from the release info box: both catalogs asked at once, their pressings merged into albums and rows, and the small pictures of the pressings fetched for the page.
    - `metadata.py`: what a release and its tracks are, matching titles, downloads, and reading Bandcamp's pages.
    - `genres.py`: the table of styles to broad genres.
  - `capture/`: recording from the audio interface.
    - `record_worker.py`: the recording process: PortAudio (or a file, for tests), the WAV and `live.py`, talking to the server in JSON lines.
    - `live.py`: what a rip's page says while it records: the meters, what's happening at the turntable, and the advice, from the same scan as `levels.py` (`levels.Scanner`, fed as the audio comes in).
    - `rig.py`: problems with the turntable and what recorded it: hum, the wrong speed, channel faults and dropouts.
    - `take.py`: what the server and the recording process both go by for a take: its hidden file's name, and auto-stop's wait.
    - `monitor_worker.py`: the Monitor button's process: the input played through the Mac's output while it comes in.
    - `coreaudio.py`: whether an interface is still there, and at what rate, asked of Core Audio directly.
  - Beside the packages, `cli.py`, the command line, and what they all share:
    - `paths.py`: every place Leadertape keeps things (rips, cache, Discogs token, default folders), each movable by an environment variable.
    - `settings.py`: reading and writing `settings.json` (what's in it is `server/schemas.Defaults`): newer settings or ones that can't be read are left as they are, and said to be.
    - `events.py`: progress goes through `emit()`, printed by default. A caller can collect the events instead, and cancel a run, which also stops the child process it's waiting on (ffmpeg). How far a long piece of work has got goes the same way to a caller that follows it: the work says how far it is, 0–1 (ffmpeg's `-progress`, or the chunks of Leadertape's own cleanup steps), and each layer around it says what share of its own work that is (`portion`, `Parts`).
    - `folders.py`: the two folders of the person's: which they are, and whether they can be written to.
    - `inputs.py`: the input files and facts about them (a checksum, a length in words), and the Trash, the Finder and notifications.
    - `macos.py`: where in System Settings Leadertape sends the person, for the macOS it runs on, from `system_settings.json`.
  - `server/`: the web app.
    - `app.py`: `create_app`, which puts the server together: who it answers, what it says when something goes wrong, the API and the page.
    - `routes/`: the API's endpoints, a module for each area: `new_rip.py`, `rip.py` (a rip and its plan), `listening.py`, `files.py` (with the report), `recording.py`, `settings.py`, and `activity.py` (what the title bar, the sidebar and the Mac app ask).
    - `shared.py`: what those share, one of each: the job manager, the recorder, the two folders, the settings and their lock.
    - `views.py`: what the page is told about a plan, as plain functions that need no server.
    - `previews.py`: the cache of the stretches of a recording the page plays.
    - `schemas.py`: every shape the API sends or accepts. The server checks its answers against them, and `python -m leadertape.server.openapi` generates the page's TypeScript types from them (`web/src/api.gen.ts`). A test fails if that file is out of date.
    - `jobs.py`: the rips, from the moment Record is pressed (or a file is dropped), each in its own folder (with the release info it was given, and its recording's checksum, so a recording that's moved can be found again: `locate`); ID'ing tracks and making files run one at a time in a background thread, held while something records.
    - `recorder.py`: the recording (a "take" in the code): starts the recording process for its rip, keeps what it says for the page, gives the recording to the rip at Stop, and settles recordings left unfinished.
    - `notices.py`: the macOS notifications, each sent only if switched on in Settings.
    - `shell.py`: `serve --app`, the engine as the Mac app starts it: a ready line, the notifications and what's running as JSON on stdout, the app's own token, and stopping when stdin closes; and what the app asks before quitting.
    - `webbuild.py`: builds the page, at install and when `serve` finds it out of date.
- `site/`: leadertape.app, on Cloudflare: the home page and the update feed, which counts the checks by version (`site/README.md`).
- `web/`: the page, in React, TypeScript and Tailwind, built by Vite into `src/leadertape/server/static/` (git-ignored).
  - `JobPage.tsx`: a rip's page: its stage before the tracks are ID'd (`RipStages.tsx`: Record, the recording being made, its release info), its progress (while the files are made, the tracks as a checklist), the files once made (shown once: `made_seen`), then the review (which stays after the files are made, and asks before Make files replaces files of the same names).
  - `Home.tsx`: New rip. `Rips.tsx`: every rip. `nav.ts`: the routes; `activity.ts`: what's running and the rips, for the title bar and the sidebar; `Shell.tsx`: the frame (title bar, sidebar, action bar); `host.ts`: browser or Mac app, and every message between the page and the app (`docs/mac-app.md`, “The bridge”, says what each is for).
  - `fakehost.tsx`: the pretend app of `--fake-host`. A second script in the build (`vite.config.ts`), `fakehost.js` beside the page, which the server serves, and puts before the page's own script, only under that flag.
  - `Tracklist.tsx`: the release info box, what's read from it, its explainer (**what Leadertape reads**), and keeping a rip's.
  - `Report.tsx`: **View report**: the report in a modal, from `GET /api/jobs/{id}/report/data`, the plan the files were made with (`plan-made.json`).
  - `Output.tsx`: what's made, in Settings and each rip's Output format box; the volume, set with the cleanup.
  - `Review.tsx`: the review, drawn on the waveform in `Waveform.tsx`, with the cleanup controls in `Cleanup.tsx` and the EQ in `Eq.tsx`.
  - `player.ts`: the single audio player every Play button shares.
  - `Record.tsx`: Record (the interface, the live meter and Record, in its box) and the recording as it's made.

## Tests

```
.venv/bin/pytest
```

While you work, run the quick tests, the ones that don't rip, serve or record:

```
.venv/bin/pytest -m "not slow"
```

That's 434 of the 739 tests, in about 20 seconds on a Mac, where the whole suite takes under 2 minutes. Run the whole suite before a pull request. A test is marked `slow` by the fixtures it uses (`offline_rip`, `job`, `client`, `server` and the like), plus a few named in `tests/conftest.py` that are slow without them (they make minutes of audio of their own) or quick despite them. `.venv/bin/pytest -m "not slow" --durations=20` shows whether a quick test has grown slow.

To run the tests nearest what you changed (the engine's modules are in `src/leadertape/`, the tests in `tests/`, those of the audio itself in `tests/sound/`):

| What changed | Tests |
|---|---|
| `catalogs/tracklist.py`, `catalogs/links.py` | `test_tracklist.py` |
| `rip/release_info.py`, `catalogs/services.py`, `catalogs/discogs.py`, `catalogs/musicbrainz.py`, `catalogs/genres.py`, `catalogs/metadata.py` | `test_services.py`, `test_musicbrainz.py`, `test_misc.py` |
| `rip/pipeline.py`, `rip/plan.py`, `rip/preview.py`, `events.py` | `test_plan.py`, `sound/test_make_progress.py` |
| `rip/encoding.py` | `test_output.py`, `sound/test_loud.py`, `sound/test_speed.py`, `sound/test_make_progress.py` |
| `rip/checking.py` | `sound/test_levels.py`, `sound/test_rig.py`, `sound/test_wow.py`, `sound/test_speed.py` |
| `rip/recording_cache.py`, `rip/waveform.py` | `test_server_review.py`, `test_server_files.py`, `test_plan.py`, `sound/test_audio.py` |
| `rip/output.py`, `rip/tagging.py`, `rip/archive.py` | `test_output.py`, `test_covers.py` |
| `rip/art.py` | `test_covers.py` |
| `rip/reporting.py` | `test_reporting.py` |
| `rip/migrate.py`, `settings.py`, `tests/fixtures/` | `test_migrate.py` |
| `sound/cleanup/clean.py`, `sound/cleanup/clicks.py` | `sound/test_clean.py`, `sound/test_clicks.py` |
| `sound/sound_types.py`, `rip/sound_code.py` | `test_sound_code.py`, `test_plan.py`, `sound/test_clean.py`, `test_server_cleanup.py` |
| `sound/cleanup/crackle.py` | `sound/test_crackle.py` |
| `sound/cleanup/limiter.py` | `sound/test_limiter.py`, `sound/test_loud.py` |
| `sound/levels.py` | `sound/test_levels.py` |
| `capture/rig.py` | `sound/test_rig.py` |
| `capture/live.py` | `sound/test_live.py` |
| `rip/recorded.py` | `test_recorded.py` |
| `sound/audio.py`, `sound/track_edges.py`, `inputs.py` | `sound/test_audio.py`, `test_misc.py` |
| `sound/wavfile.py`, `capture/take.py`, `capture/record_worker.py`, `server/recorder.py` | `test_record.py` |
| `capture/coreaudio.py` | `sound/test_coreaudio.py` (macOS only) |
| `server/app.py`, `server/routes/`, `server/shared.py`, `server/jobs.py` | `test_server_*.py`, `test_record.py`, `test_notifications.py` |
| `server/views.py` | `test_views.py`, `test_server_*.py` |
| `server/notices.py` | `test_notifications.py` |
| `server/schemas.py` | `test_openapi.py`, `test_server_*.py` |
| `cli.py` (`serve`), `server/shell.py` | `test_serve.py` |
| `web/` | `test_e2e_*.py`, a file for each screen, and the page's own tests beside its files (`web/src/*.test.ts`): `npm test` in `web/` |

The browser tests (`tests/test_e2e_*.py`) need the page built and Playwright's browser: `.venv/bin/playwright install webkit`. The test run builds the page itself, once before any test starts, when `web/` has changed since the last build, so the browser tests never run against an old page. If it can't (no Node, a failed build), the browser tests skip and say why. Set `LEADERTAPE_REQUIRE_E2E=1` when they must run: then a page that can't be built, or Playwright missing, ends the run with an error instead of a quiet skip. They run in WebKit, the engine of Safari and of the Mac app's window, so the page in a browser is checked in Safari's engine, and not in Chrome. To try it there by hand: `.venv/bin/playwright install chromium` once, then `LEADERTAPE_E2E_BROWSER=chromium .venv/bin/pytest tests/test_e2e_*.py`. With `LEADERTAPE_SHOTS=<folder>`, they save screenshots of each screen, light and dark, at 1320 × 840 and 1100 × 700. With `LEADERTAPE_FAILURES=<folder>`, a browser test that fails leaves what it saw in `<folder>/<test name>/`: a screenshot of each page, the console messages and page errors (`console.txt`), and a Playwright trace of every step (`trace-1.zip`, opened with `.venv/bin/playwright show-trace`). With only `LEADERTAPE_SHOTS` set, they go in its `failed/` folder. The trace is recorded only while one of the two is set, as it slows the browser tests by about a third. No test looks anything up online. Each passes its own services (its own catalogs), and a guard fails any test that tries to. Every location in `paths.py` is a fresh temporary folder in every test, so tests can't touch your rips, cache or token. A test still running after 5 minutes has hung: it's stopped, with a traceback (`pytest-timeout`).

## Sponsors

Leadertape is free. If it has ripped a record or two for you, you can [sponsor it on GitHub](https://github.com/sponsors/mygoodgomez), once or every month.

Thank you to the sponsors who asked to be listed here:

- No one yet.

## Licence and source

Leadertape is free software: you can share and change it under the GNU General Public License, version 3 or (at your option) any later version (`GPL-3.0-or-later`). See [LICENSE](LICENSE). Copyright © 2026 Nikki Gomez.

It uses mutagen (GPL-2.0-or-later) to write the tags, which is one reason Leadertape is under the GPL too. Contributions are welcome under the terms in [CONTRIBUTING.md](CONTRIBUTING.md).

The source of each release is the tag `v<version>` here (Leadertape 0.5.0 is `v0.5.0`). The app's **About Leadertape › Acknowledgements** has the licences of everything in it: Python, the Python packages, ffmpeg (LGPL) and Sparkle.
