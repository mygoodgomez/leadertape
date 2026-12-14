"""What the analysis asks the outside world: the catalogs that know releases, and downloads.

`pipeline.analyse` is given a `Services` instead of calling these modules itself, so a test (or another
front end) can pass its own: no catalogs, catalogs that answer from a fixture, a fetch that refuses.
`Services.default()` is what the CLI and the web app use.

Catalogs are tried in order to find a release from the tracklist's artist, album and titles. A release
link in the tracklist is read by the catalog that knows its site. Adding a catalog is a class with
`find` and `read`, added to `catalogs()`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from . import discogs, links, metadata
from .metadata import Release


class Catalog(Protocol):
    name: str                 # the kind of link it reads (links.kind): "apple", "discogs", "bandcamp"
    label: str                # for people: "Apple Music"
    searchable: bool          # whether `find` can search it (else it only reads links)
    own_album: bool           # its album name beats the tracklist's (else a Discogs page's name wins)

    def find(self, artist: str, album: str, titles: list[str], catno: str) -> Release | None: ...
    def read(self, url: str) -> Release | None: ...


class AppleMusic:
    name, label, searchable, own_album = "apple", "Apple Music", True, True

    def find(self, artist, album, titles, catno):
        return metadata.itunes_release(artist, album, titles) if album else None

    def read(self, url):
        found = links.apple_id(url)
        return metadata.itunes_lookup(*found) if found else None


class Discogs:
    """Asked with Leadertape's key or a token (discogs.usable): without either, Discogs is neither searched nor read."""
    name, label, own_album = "discogs", "Discogs", False

    @property
    def searchable(self) -> bool:
        return discogs.usable()

    def find(self, artist, album, titles, catno):
        return discogs.find_release(artist, metadata.album_base(album), titles, catno=catno)

    def read(self, url):
        if release_id := discogs.release_id_from_url(url):
            return discogs.get_release(release_id)
        if master_id := discogs.master_id_from_url(url):
            return discogs.get_release(discogs.earliest_vinyl(master_id))
        return None


class Bandcamp:
    name, label, searchable, own_album = "bandcamp", "Bandcamp", False, False

    def find(self, artist, album, titles, catno):
        return None

    def read(self, url):
        return metadata.bandcamp_release(url)


def catalogs() -> list[Catalog]:
    """Apple Music, Discogs (searched with a token) and Bandcamp (links only)."""
    return [AppleMusic(), Discogs(), Bandcamp()]


@dataclass
class Services:
    catalogs: list[Catalog] = field(default_factory=list)
    fetch: Callable[[str], bytes] = metadata.fetch     # downloads preview clips

    @classmethod
    def default(cls, opts=None) -> "Services":
        return cls(catalogs=catalogs())
