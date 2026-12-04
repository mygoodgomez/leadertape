"""What the analysis asks the outside world: Claude's judgement calls, and the catalogs that know releases.

`pipeline.analyse` is given a `Services` instead of calling these modules itself, so a test (or another
front end) can pass its own: a judge that answers from a fixture, no catalogs, a fetch that refuses.
`Services.default(opts)` is what the CLI and the web app use.

Catalogs are tried in order to find a release from the tracklist's artist, album and titles. When none
has it, Claude searches the web and names pages (a Discogs release, a Bandcamp album); each catalog
then reads the page it knows. Adding a catalog is a class with `find` and `read`, added to `catalogs()`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from . import discogs, judgement, metadata
from .metadata import Release


class Judge(Protocol):
    def read_tracklist(self, image: Path) -> dict: ...
    def read_tracklist_text(self, text: str) -> dict: ...
    def resolve_release(self, artist: str, album: str, rows: list[dict]) -> dict: ...
    def review(self, findings: dict) -> dict: ...


@dataclass
class ClaudeJudge:
    """Claude, through `claude -p` (your Claude Code subscription)."""
    model: str = "opus"

    def read_tracklist(self, image: Path) -> dict:
        return judgement.read_tracklist(image, model=self.model)

    def read_tracklist_text(self, text: str) -> dict:
        return judgement.read_tracklist_text(text, model=self.model)

    def resolve_release(self, artist: str, album: str, rows: list[dict]) -> dict:
        return judgement.resolve_release(artist, album, rows, model=self.model)

    def review(self, findings: dict) -> dict:
        return judgement.review(findings, model=self.model)


class Catalog(Protocol):
    name: str                 # the key Claude's web search names its page under: "discogs", "bandcamp"
    label: str                # for people: "Apple Music"
    searchable: bool          # whether `find` can search it (else it only reads pages Claude found)
    own_album: bool           # its album name beats the screenshot's (else Apple/Discogs screenshots win)

    def find(self, artist: str, album: str, titles: list[str], catno: str) -> Release | None: ...
    def read(self, url: str) -> Release | None: ...


class AppleMusic:
    name, label, searchable, own_album = "apple", "Apple Music", True, True

    def find(self, artist, album, titles, catno):
        return metadata.itunes_release(artist, album, titles) if album else None

    def read(self, url):
        return None


class Discogs:
    name, label, searchable, own_album = "discogs", "Discogs", True, False

    def find(self, artist, album, titles, catno):
        return discogs.find_release(artist, metadata.album_base(album), titles, catno=catno)

    def read(self, url):
        release_id = discogs.release_id_from_url(url)
        return discogs.get_release(release_id) if release_id else None


class Bandcamp:
    name, label, searchable, own_album = "bandcamp", "Bandcamp", False, False

    def find(self, artist, album, titles, catno):
        return None

    def read(self, url):
        return metadata.bandcamp_release(url)


def catalogs() -> list[Catalog]:
    """Apple Music, Discogs (with a token), and Bandcamp pages."""
    return [AppleMusic(), *([Discogs()] if discogs.token() else []), Bandcamp()]


@dataclass
class Services:
    judge: Judge | None                         # None: no Claude (needs a tracklist file; no web search, no review)
    catalogs: list[Catalog] = field(default_factory=list)
    fetch: Callable[[str], bytes] = metadata.fetch     # downloads preview clips

    @classmethod
    def default(cls, opts) -> "Services":
        return cls(judge=ClaudeJudge(opts.model) if opts.use_claude else None, catalogs=catalogs())
