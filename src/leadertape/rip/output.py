"""What a rip makes: which formats, at what bit depth, sample rate and level, and what the files and folders
are called. With nothing set it's 320 kbps MP3s at −1 dBFS, named 'Artist - Title.mp3', in a folder per
release, 'Artist - Album/'.

Templates name the files and folders. A field with no value drops out together with the separator next
to it, so '{catno} - {artist} - {title}' gives 'Artist - Title' when there's no catalogue number, and
'{album} [{catno}]' gives 'Album'. In a folder template, '/' makes subfolders.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import LeadertapeError
from ..sound import audio
from ..sound.audio import Format
from .tagging import safe_filename

FORMATS = {f.key: f for f in (
    Format("mp3", "MP3", "MP3s", ".mp3", "libmp3lame", "audio/mpeg", lossless=False),
    Format("aiff", "AIFF", "AIFFs", ".aiff", "pcm_s{bits}be", "audio/aiff"),
    Format("wav", "WAV", "WAVs", ".wav", "pcm_s{bits}le", "audio/wav"),
    Format("flac", "FLAC", "FLACs", ".flac", "flac", "audio/flac"),
    Format("alac", "ALAC", "ALAC files", ".m4a", "alac", "audio/mp4"),
)}
MP3_QUALITIES = {"320": "320 kbps", "256": "256 kbps", "192": "192 kbps", "v0": "V0"}   # constant bit rates, or V0 (variable)
BITS = (16, 24)
# The lossless files' sample rate: the recording's; 44.1 or 48 kHz; or at most 48 kHz, which takes 88.2 and
# 176.4 kHz to 44.1 and 96 and 192 kHz to 48, by a whole factor, for players that play nothing higher (CDJs).
RATES = {"source": "the recording's rate", "44100": "44.1 kHz", "48000": "48 kHz", "max48": "at most 48 kHz"}
LEVELS = {"peak": "peak −1 dBFS", "as-recorded": "as recorded"}

FIELDS = ("artist", "title", "album", "album_artist", "label", "catno", "year", "genre", "position", "number",
          "total", "date")
DEFAULT_NAME = "{artist} - {title}"
DEFAULT_FOLDER = "{album_artist} - {album}"     # a folder per release
NAMELESS_FOLDER = "Vinyl Rips {date}"           # for a track whose folder name comes out empty (see `folders`)
FIELD = re.compile(r"\{(\w*)\}")
SEPARATORS = " -–—_.,;:|·~+#"
BRACKETS = {"(": ")", "[": "]"}


@dataclass
class OutputSpec:
    formats: list[str] = field(default_factory=lambda: ["mp3"])
    mp3: str = "320"                     # 320 (kbps, constant) | v0 (the best variable bit rate)
    bits: int = 24                       # lossless files: 16 (dithered) or 24
    rate: str = "source"                 # lossless files: see RATES
    level: str = "peak"                  # peak | as-recorded (a loudness target, `Options.loud`, overrides both)
    name: str = DEFAULT_NAME
    folder: str = DEFAULT_FOLDER
    archive: bool = False                # also write a cue sheet beside the recording (see archive.py)
    one_file: bool = False               # also make the whole rip as one file, beside the tracks (see one_file.py)

    def check(self) -> "OutputSpec":
        """Itself, with every setting checked (a LeadertapeError says what's wrong) and the formats in a
        stable order, without repeats."""
        unknown = [f for f in self.formats if f not in FORMATS]
        if unknown:
            raise LeadertapeError(f"Unknown format {unknown[0]!r}: the formats are {', '.join(FORMATS)}.")
        if not self.formats:
            raise LeadertapeError("Choose at least one format.")
        self.formats = list(dict.fromkeys(self.formats))
        if self.mp3 not in MP3_QUALITIES:
            raise LeadertapeError(f"The MP3 quality is {', '.join(MP3_QUALITIES)}, not {self.mp3!r}.")
        if self.bits not in BITS:
            raise LeadertapeError(f"The bit depth is 16 or 24, not {self.bits!r}.")
        if self.rate not in RATES:
            raise LeadertapeError(f"The sample rate is {', '.join(RATES)}, not {self.rate!r}.")
        if self.level not in LEVELS:
            raise LeadertapeError(f"The level is {' or '.join(LEVELS)}, not {self.level!r}.")
        self.name = check_template(self.name or DEFAULT_NAME, "file name")
        self.folder = check_template(self.folder or DEFAULT_FOLDER, "folder name", folders=True)
        return self

    @property
    def words(self) -> str:
        """What the files are called on the page and in messages: 'MP3s', 'AIFFs', or 'files' for several."""
        return FORMATS[self.formats[0]].plural if len(self.formats) == 1 else "files"

    @property
    def subfolders(self) -> bool:
        """With more than one format, each goes in its own folder (AIFF/, MP3/)."""
        return len(self.formats) > 1

    def path(self, folder: Path, name: str, key: str) -> Path:
        """Where the file of format `key` called `name` goes, for a track in `folder`: in its format's own
        folder, with more than one format."""
        fmt = FORMATS[key]
        return (folder / fmt.name if self.subfolders else folder) / f"{name}{fmt.ext}"

    def describe(self) -> str:
        """'AIFF (24-bit, the recording's rate) and MP3 (320 kbps)', for the report."""
        lossless = f"{self.bits}-bit{', dithered' if self.bits == 16 else ''}, {RATES[self.rate]}"
        parts = [f"{FORMATS[f].name} ({lossless if FORMATS[f].lossless else MP3_QUALITIES[self.mp3]})"
                 for f in self.formats]
        if len(parts) == 1:
            return parts[0]
        return ", ".join(parts[:-1]) + " and " + parts[-1]


def lossless_rate(rate: str, source: int) -> int:
    """The sample rate of the lossless files, for a recording at `source` Hz."""
    if rate == "source":
        return source
    if rate == "max48":
        return source if source <= 48000 else audio.mp3_rate(source)
    return int(rate)


# --- templates -------------------------------------------------------------------------------------

def check_template(template: str, what: str, folders: bool = False) -> str:
    template = template.strip()
    for m in FIELD.finditer(template):
        if m.group(1) not in FIELDS:
            raise LeadertapeError(f"The {what} has {m.group(0)}, which isn't a field. The fields are "
                                + ", ".join(f"{{{f}}}" for f in FIELDS) + ".")
    if not folders and ("/" in template or "\\" in template):
        raise LeadertapeError("A file name can't have / in it: put subfolders in the folder name.")
    if len(template) > 300:
        raise LeadertapeError(f"The {what} is too long.")
    return template


def render(template: str, values: dict[str, str]) -> list[str]:
    """The template filled in from `values`, as path parts (one, for a file name), each safe to use as a
    file name. Empty parts (a folder whose fields are all empty) are left out."""
    parts = [_fill(part, values) for part in re.split(r"[/\\]", template)]
    return [safe_filename(p) for p in parts if p.strip(SEPARATORS)]


def folders(template: str, values: dict[str, str]) -> list[str]:
    """The folder a track's files go in, from the template, as path parts. With a value for none of its fields
    (a rip with no artist or album yet, by default), it's NAMELESS_FOLDER, so files never lie loose among the
    folders."""
    return render(template, values) or render(NAMELESS_FOLDER, values)


def file_name(template: str, values: dict[str, str]) -> str:
    """A file's name (without its extension), from the template."""
    return (render(template, values) or ["Untitled"])[0]


def free_name(base: str, taken: set[str]) -> str:
    """`base`, or that with ' (2)' and so on, if a file has it (`taken`: the names in its folder, in lower case)."""
    name, n = base, 2
    while name.lower() in taken:
        name, n = f"{base} ({n})", n + 1
    return name


def _fill(part: str, values: dict[str, str]) -> str:
    """One path part of a template filled in. An empty field takes the separator before it with it (or,
    with nothing before it, the one after), and the brackets around it."""
    pieces = FIELD.split(part)          # literal, field name, literal, … ending on a literal
    pieces[1::2] = [(values.get(name) or "").strip() for name in pieces[1::2]]
    for i in range(1, len(pieces), 2):
        if pieces[i]:
            continue
        opening = pieces[i - 1].rstrip()
        if opening[-1:] in BRACKETS and pieces[i + 1].lstrip().startswith(BRACKETS[opening[-1]]):
            pieces[i - 1], pieces[i + 1] = opening[:-1], pieces[i + 1].lstrip()[1:]
        if "".join(pieces[:i]).strip(SEPARATORS):
            pieces[i - 1] = pieces[i - 1].rstrip(SEPARATORS)
        else:
            pieces[i + 1] = pieces[i + 1].lstrip(SEPARATORS)
    return re.sub(r"\s+", " ", "".join(pieces)).strip()


def label_and_catno(label: str | None, catno: str = "") -> tuple[str, str]:
    """The label and the catalogue number, from a release's label as it's kept ('Label – CATNO', the first
    of several) and a catalogue number typed in the tracklist, which wins."""
    first = (label or "").split(", ")[0]
    name, _, number = first.partition(" – ")
    number = catno or number
    return name.strip(), "" if number.strip().lower() == "none" else number.strip()


# A made-up track, for Settings to show what the names make of one.
EXAMPLE = {"artist": "Halden Ross", "title": "Tannoy", "album": "Night Shift EP", "album_artist": "Halden Ross",
           "label": "Tarn Records", "catno": "TARN 004", "year": "1996", "genre": "Techno", "position": "A1", "number": "01",
           "total": "4", "date": "2026-12-07"}
