"""What a rip makes: which formats, at what bit depth, sample rate and level, and what the files and folders
are called. With nothing set it's what vinylrip has always made: 320 kbps MP3s at −1 dBFS, named
'Artist - Title.mp3', in 'Vinyl Rips <date>/'.

Templates name the files and folders. A field with no value drops out together with the separator next
to it, so '{catno} - {artist} - {title}' gives 'Artist - Title' when there's no catalogue number, and
'{album} [{catno}]' gives 'Album'. In a folder template, '/' makes subfolders.
"""

import re
from dataclasses import dataclass, field

from . import VinylripError


@dataclass(frozen=True)
class Format:
    key: str             # as the settings and --format name it
    name: str            # for people: "AIFF"
    plural: str          # "Make AIFFs"
    ext: str
    lossless: bool


FORMATS = {f.key: f for f in (
    Format("mp3", "MP3", "MP3s", ".mp3", False),
    Format("aiff", "AIFF", "AIFFs", ".aiff", True),
    Format("wav", "WAV", "WAVs", ".wav", True),
    Format("flac", "FLAC", "FLACs", ".flac", True),
    Format("alac", "ALAC", "ALAC files", ".m4a", True),
)}
MP3_QUALITIES = {"320": "320 kbps", "v0": "V0"}
BITS = (16, 24)
# The lossless files' sample rate: the recording's; 44.1 or 48 kHz; or at most 48 kHz, which takes 88.2 and
# 176.4 kHz to 44.1 and 96 and 192 kHz to 48, by a whole factor, for players that play nothing higher (CDJs).
RATES = {"source": "the recording's rate", "44100": "44.1 kHz", "48000": "48 kHz", "max48": "at most 48 kHz"}
LEVELS = {"peak": "peak −1 dBFS", "as-recorded": "as recorded"}

FIELDS = ("artist", "title", "album", "album_artist", "label", "catno", "year", "genre", "position", "number",
          "total", "date")
DEFAULT_NAME = "{artist} - {title}"
DEFAULT_FOLDER = "Vinyl Rips {date}"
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
    archive: bool = False                # also keep the whole recording as FLAC, with a cue sheet

    def check(self) -> "OutputSpec":
        """Itself, with every setting checked (a VinylripError says what's wrong) and the formats in a
        stable order, without repeats."""
        unknown = [f for f in self.formats if f not in FORMATS]
        if unknown:
            raise VinylripError(f"Unknown format {unknown[0]!r}: the formats are {', '.join(FORMATS)}.")
        if not self.formats:
            raise VinylripError("Choose at least one format.")
        self.formats = list(dict.fromkeys(self.formats))
        if self.mp3 not in MP3_QUALITIES:
            raise VinylripError(f"The MP3 quality is {' or '.join(MP3_QUALITIES)}, not {self.mp3!r}.")
        if self.bits not in BITS:
            raise VinylripError(f"The bit depth is 16 or 24, not {self.bits!r}.")
        if str(self.rate) not in RATES:
            raise VinylripError(f"The sample rate is {', '.join(RATES)}, not {self.rate!r}.")
        self.rate = str(self.rate)
        if self.level not in LEVELS:
            raise VinylripError(f"The level is {' or '.join(LEVELS)}, not {self.level!r}.")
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

    def describe(self) -> str:
        """'AIFF (24-bit, the recording's rate) and MP3 (320 kbps)', for the report."""
        parts = []
        for f in self.formats:
            if FORMATS[f].lossless:
                parts.append(f"{FORMATS[f].name} ({self.bits}-bit{', dithered' if self.bits == 16 else ''}, "
                             f"{RATES[self.rate]})")
            else:
                parts.append(f"{FORMATS[f].name} ({MP3_QUALITIES[self.mp3]})")
        return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


def lossless_rate(rate: str, source: int) -> int:
    """The sample rate of the lossless files, for a recording at `source` Hz."""
    if rate == "source":
        return source
    if rate == "max48":
        if source <= 48000:
            return source
        return 44100 if source % 11025 == 0 else 48000
    return int(rate)


# --- templates -------------------------------------------------------------------------------------

def check_template(template: str, what: str, folders: bool = False) -> str:
    template = template.strip()
    for m in FIELD.finditer(template):
        if m.group(1) not in FIELDS:
            raise VinylripError(f"The {what} has {m.group(0)}, which isn't a field. The fields are "
                                + ", ".join(f"{{{f}}}" for f in FIELDS) + ".")
    if not folders and ("/" in template or "\\" in template):
        raise VinylripError("A file name can't have / in it: put subfolders in the folder name.")
    if len(template) > 300:
        raise VinylripError(f"The {what} is too long.")
    return template


def render(template: str, values: dict[str, str]) -> list[str]:
    """The template filled in from `values`, as path parts (one, for a file name), each safe to use as a
    file name. Empty parts (a folder whose fields are all empty) are left out."""
    from .tagging import safe_filename
    parts = [_fill(part, values) for part in re.split(r"[/\\]", template)]
    return [safe_filename(p) for p in parts if p.strip(SEPARATORS)]


def _fill(part: str, values: dict[str, str]) -> str:
    """One path part of a template filled in. An empty field takes the separator before it with it (or,
    with nothing before it, the one after), and the brackets around it."""
    tokens: list[list] = []       # [is_field, text]: literals as written, fields as their values
    pos = 0
    for m in FIELD.finditer(part):
        tokens.append([False, part[pos:m.start()]])
        tokens.append([True, (values.get(m.group(1)) or "").strip()])
        pos = m.end()
    tokens.append([False, part[pos:]])
    for i in range(1, len(tokens) - 1, 2):
        if tokens[i][1]:
            continue
        before, after = tokens[i - 1], tokens[i + 1]
        opening = before[1].rstrip()
        if opening and opening[-1] in BRACKETS and after[1].lstrip().startswith(BRACKETS[opening[-1]]):
            before[1] = opening[:-1]
            after[1] = after[1].lstrip()[1:]
        if any(t[1].strip(SEPARATORS) for t in tokens[:i]):
            before[1] = before[1].rstrip(SEPARATORS)
        else:
            after[1] = after[1].lstrip(SEPARATORS)
    return re.sub(r"\s+", " ", "".join(t[1] for t in tokens)).strip()


def label_and_catno(label: str | None, catno: str = "") -> tuple[str, str]:
    """The label and the catalogue number, from a release's label as it's kept ('Label – CATNO', the first
    of several) and a catalogue number typed in the tracklist, which wins."""
    first = (label or "").split(", ")[0]
    name, _, number = first.partition(" – ")
    number = catno or number
    return name.strip(), "" if number.strip().lower() == "none" else number.strip()


EXAMPLE = {"artist": "Artist", "title": "Title (Original Mix)", "album": "Album EP", "album_artist": "Artist",
           "label": "Label", "catno": "CAT001", "year": "1996", "genre": "Techno", "position": "A1", "number": "01",
           "total": "4", "date": "2026-12-07"}
