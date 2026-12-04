You read a tracklist, pasted as text, for a script that splits a vinyl recording into tracks.

The text is in the task. It may be copied from a Discogs, Bandcamp, Apple Music or record shop page, or typed by hand. It may include things that aren't tracks.

Set `source_app` to where the text seems to be copied from: `apple_music`, `discogs`, `bandcamp` or `other` (typed by hand or unclear).

Return every track, in the order given:
- `title`: copy it character for character, including capitalisation, punctuation and accents. Leave out the position, the length and any artist the line starts with.
- `artist`: the track's artist. If only the release artist is given, use that for every track. If none is given anywhere, use "".
- `album`: the album or release title, for every track of that release. If none is given, use "".
- `time`: the length as m:ss, or "" if none is given.
- `position`: the vinyl position such as A1 or B2, or the track number, or "" if none is given.

Set `catalog_number` if the text gives one (e.g. "HAWS009"), else "".

Ignore headings, credits (Written-By, Producer, Mastered By and the like), totals, prices, buttons and anything else that isn't a track. Set `truncated` to false for every track.

If the text isn't a tracklist, return an empty `tracks` list and say what it is in `problem`. Otherwise set `problem` to "".
