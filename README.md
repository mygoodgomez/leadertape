<div align="center">

<img src="site/public/icon.png" width="128" alt="Leadertape's icon">

# Leadertape

**Rip vinyl into cleaned, tagged tracks.**

[Website](https://leadertape.app) · [Download](https://github.com/mygoodgomez/leadertape/releases/latest) · [Guide](docs/guide.md) · [What's new](CHANGELOG.md) · [Sponsor](https://github.com/sponsors/mygoodgomez)

[![Latest release](https://img.shields.io/github/v/release/mygoodgomez/leadertape?style=flat-square&label=release&color=ff4f00)](https://github.com/mygoodgomez/leadertape/releases/latest)
[![macOS 14 or later, Apple silicon](https://img.shields.io/badge/macOS_14+-Apple_silicon-111111?style=flat-square)](#install)
[![Licence: GPL 3.0 or later](https://img.shields.io/badge/licence-GPL--3.0--or--later-111111?style=flat-square)](LICENSE)

<img src="docs/readme-window.png" width="824" alt="Leadertape's window: a rip's review, with the recording's waveform split into its four tracks on two sides, the track list below it, and the cleanup, EQ and output settings at the right">

</div>

Record some vinyl and tell Leadertape which release it is. It finds where each track starts and ends, cleans up the clicks and crackle, and makes tagged files with cover art.

It's a free Mac app. There's no account, no subscription and no AI model in the loop.

## Install

1. [Download the latest release](https://github.com/mygoodgomez/leadertape/releases/latest) (the `.dmg`).
2. Open it, and drag Leadertape into Applications.
3. Allow the microphone when it asks: that's how macOS lets an app record from an audio interface.

You need macOS 14 or later, on a Mac with Apple silicon.

## How it works

1. **Record** a side, or drop in a recording you already have (WAV, AIFF, FLAC or MP3).
2. **Say what it is.** Search Discogs and MusicBrainz, paste a link from either or from Bandcamp, or type the tracklist. For a white label or a dubplate, say it isn't released: its tracks are found from the gaps. For a mix, give the time each track starts, first on its line (`5:48 Artist – Title`), and each starts there.
3. **Leadertape IDs the tracks:** which ones you recorded, and where each starts and ends.
4. **Review.** Listen, move a start or end, fix a tag, and choose how much to clean.
5. **Make files:** MP3, AIFF, WAV, FLAC or ALAC. Your original recording is never changed.

## Features

- **Recording:** level meters, live monitoring, and warnings about clipping, hum or a dead channel while the side plays.
- **Cleanup:** take out clicks, crackle, hiss and rumble, gently or aggressively. Hear the original, the cleaned version, or only what's being removed.
- **Speed and wow:** correct a turntable that ran a little fast or slow, or a record pressed off-center.
- **EQ and volume:** a three-band EQ visualized on a live spectrum. Match tracks by peak or loudness, or leave the levels as recorded.
- **Tags:** title, artist, album, track number, year, genre and cover, ready for your library or DJ software.
- **File names:** name files and folders your way, and add a cue sheet, or the whole rip as one file, if you want them.

The [guide](docs/guide.md) covers all of it, including [what Leadertape can't do](docs/guide.md#limits).

## Privacy

Nothing about you or your records is sent anywhere. Leadertape only asks Discogs, MusicBrainz, the Cover Art Archive and Bandcamp about releases, and leadertape.app for updates.

## Run it from source

Leadertape also runs as a command line and a page in the browser, on Apple silicon or Intel:

```sh
brew install python@3.13 ffmpeg node
git clone https://github.com/mygoodgomez/leadertape.git
cd leadertape
"$(brew --prefix)/bin/python3.13" -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/leadertape serve    # then open http://127.0.0.1:8765
```

From source, Discogs needs [a free token of your own](docs/from-source.md#discogs-token). [Leadertape from source](docs/from-source.md) has the rest: the command line, building the Mac app, the code and the tests.

## Contributing

Found a bug, or have an idea? [Open an issue](https://github.com/mygoodgomez/leadertape/issues). Pull requests are welcome, under the terms in [CONTRIBUTING.md](CONTRIBUTING.md).

## Sponsors

If Leadertape has ripped a record or two for you, you can [sponsor it on GitHub](https://github.com/sponsors/mygoodgomez), once or every month. Sponsors who ask to be are listed here.

## Licence

[GPL-3.0-or-later](LICENSE). Copyright © 2026 Nikki Gomez. The licences of everything in the app are in **About Leadertape › Acknowledgements**.

Leadertape uses Discogs' API but isn't affiliated with, sponsored or endorsed by Discogs. “Discogs” is a trademark of Zink Media, LLC.
