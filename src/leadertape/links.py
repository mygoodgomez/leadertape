"""Release links: which catalog a URL is for, and what it names.

- Discogs: a release (`/release/123`) or a master (`/master/123`, read as its earliest vinyl pressing). Reading
  one needs Leadertape's Discogs key or a token (discogs.usable): without either, Discogs links aren't suggested
  anywhere (`sources`), as they couldn't be read (issue vinylrip#83).
- Apple Music: an album (`music.apple.com/<country>/album/<name>/<id>`, or an older itunes.apple.com link).
- Bandcamp: an album or track page, on bandcamp.com or a label's own domain.
"""

import re

DISCOGS_RELEASE = re.compile(r"discogs\.com/(?:.*/)?release/(\d+)", re.I)
DISCOGS_MASTER = re.compile(r"discogs\.com/(?:.*/)?master/(\d+)", re.I)
APPLE = re.compile(r"(?:music|itunes|geo\.music)\.apple\.com/(?:([a-z]{2})/)?album/(?:[^/?#]+/)?(?:id)?(\d+)", re.I)
BANDCAMP = re.compile(r"^https?://[^/]+/(?:album|track)/[^/?#]+", re.I)


def host(url: str) -> str:
    """The link's host, lower case, with or without "https://" before it: "label.bandcamp.com"."""
    rest = re.sub(r"^[a-z][a-z0-9+.-]*://", "", url.strip(), flags=re.I)
    where = re.split(r"[/?#]", rest, maxsplit=1)[0]
    return where.rsplit("@", 1)[-1].split(":")[0].rstrip(".").lower()


def on_bandcamp(url: str) -> bool:
    """Whether the link is to bandcamp.com or one of its subdomains, by its host: not a link elsewhere that only has
    "bandcamp.com" in it (`https://example.com/?ref=bandcamp.com`)."""
    h = host(url)
    return h == "bandcamp.com" or h.endswith(".bandcamp.com")


def kind(url: str) -> str | None:
    """'discogs', 'apple' or 'bandcamp' (by the link's shape), else None."""
    if DISCOGS_RELEASE.search(url) or DISCOGS_MASTER.search(url):
        return "discogs"
    if APPLE.search(url):
        return "apple"
    if on_bandcamp(url) or BANDCAMP.match(url):      # (an album or track page on a label's own domain too)
        return "bandcamp"
    return None


def apple_id(url: str) -> tuple[int, str] | None:
    """(album id, storefront) from an Apple Music link."""
    m = APPLE.search(url)
    return (int(m.group(2)), (m.group(1) or "us").lower()) if m else None


def describe(url: str) -> str:
    """For people: 'Discogs release 123', 'Apple Music', 'Bandcamp (label.bandcamp.com)'."""
    if m := DISCOGS_RELEASE.search(url):
        return f"Discogs release {m.group(1)}"
    if m := DISCOGS_MASTER.search(url):
        return f"Discogs master {m.group(1)} (its earliest vinyl pressing)"
    if APPLE.search(url):
        return "Apple Music"
    if kind(url) == "bandcamp":
        return f"Bandcamp ({host(url)})"
    return url


def sources() -> str:
    """The places a release link can be to, as messages name them: "Bandcamp, Apple Music or Discogs", or without
    Discogs when it can't be asked (no key, no token). Asked as each message is made, so a token saved meanwhile
    counts."""
    from . import discogs
    return "Bandcamp, Apple Music or Discogs" if discogs.usable() else "Bandcamp or Apple Music"


def unknown() -> str:
    """Said of a link to somewhere else."""
    from . import discogs
    pages = ("Bandcamp pages, Apple Music albums and Discogs releases" if discogs.usable() else
             "Bandcamp pages and Apple Music albums")
    return (f"Leadertape can read links to {pages}. For a release elsewhere, copy the tracklist from its page and "
            "paste it instead.")
