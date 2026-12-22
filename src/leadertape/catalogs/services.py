"""What the analysis asks the outside world: the catalogs that know releases.

`pipeline.analyse` is given a `Services` instead of calling these modules itself, so a test (or another
front end) can pass its own: no catalogs, or catalogs that answer from a fixture.
`Services.default()` is what the CLI and the web app use.

Catalogs are tried in order to find a release from the tracklist's artist, album and titles. A release
link in the tracklist is read by the catalog that knows its site. A release missing track lengths (as many Discogs
vinyl releases are) has them filled in from the same pressing in another catalog, when one can find it exactly
(`same_pressing`: MusicBrainz). Adding a catalog is a class with `find`, `read` and `same_pressing`, added to
`catalogs()`.
"""

from dataclasses import dataclass, field
from typing import Protocol

from . import discogs, metadata, musicbrainz
from .metadata import Release


class Catalog(Protocol):
    name: str                 # the kind of link it reads (links.kind): "discogs", "musicbrainz", "bandcamp"
    label: str                # for people: "MusicBrainz"
    searchable: bool          # whether `find` can search it (else it only reads links)

    def find(self, artist: str, album: str, titles: list[str], catno: str) -> Release | None: ...
    def read(self, url: str) -> Release | None: ...
    def same_pressing(self, rel: Release) -> Release | None: ...    # another catalog's release, as this one has it
    # A catalog that can be searched from the release info box (search.py) has these too:
    # search(line, turn) -> list[search.Hit]: the pressings a line finds (`turn`: musicbrainz.turn's number)
    # pressings(album_id, artist, turn) -> list[search.Hit]: every pressing of one of its albums
    # album(rel) -> str: the id of the album of a release it read, for its other pressings ("" if none)


class Discogs:
    """Asked with Leadertape's key or a token (discogs.usable): without either, Discogs is neither searched nor read."""
    name, label = "discogs", "Discogs"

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

    def same_pressing(self, rel):
        return None

    def search(self, line, turn):
        return discogs.search(line)

    def pressings(self, master_id, artist, turn):
        return discogs.pressings(int(master_id), artist)

    def album(self, rel):
        rid = discogs.release_id_from_url(rel.source_url or "")
        return str(rid and discogs.master_of(rid) or "")


class MusicBrainz:
    """Needs no key or token: searched after Discogs, and always."""
    name, label, searchable = "musicbrainz", "MusicBrainz", True

    def find(self, artist, album, titles, catno):
        return musicbrainz.find_release(artist, metadata.album_base(album), titles, catno=catno)

    def read(self, url):
        release_id = musicbrainz.release_id_from_url(url)
        return musicbrainz.get_release(release_id) if release_id else None

    def same_pressing(self, rel):
        return musicbrainz.same_pressing(rel)

    def search(self, line, turn):
        return musicbrainz.search_line(line, turn)

    def pressings(self, group_id, artist, turn):
        return musicbrainz.pressings(group_id, turn)

    def album(self, rel):
        rid = musicbrainz.release_id_from_url(rel.source_url or "")
        return (rid and musicbrainz.group_of(rid)) or ""


class Bandcamp:
    name, label, searchable = "bandcamp", "Bandcamp", False

    def find(self, artist, album, titles, catno):
        return None

    def read(self, url):
        return metadata.bandcamp_release(url)

    def same_pressing(self, rel):
        return None


def catalogs() -> list[Catalog]:
    """Discogs (with Leadertape's key or a token), then MusicBrainz, and Bandcamp (links only)."""
    return [Discogs(), MusicBrainz(), Bandcamp()]


@dataclass
class Services:
    catalogs: list[Catalog] = field(default_factory=list)
    # The releases ID tracks' lookups found (release_info.looked_up), kept a while, shared by every rip a server runs:
    # the release the page says ID tracks will use is the one it uses, without asking again. None: not kept.
    lookups: dict | None = None

    @classmethod
    def default(cls, opts=None) -> "Services":
        return cls(catalogs=catalogs())
