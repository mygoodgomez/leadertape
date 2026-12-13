"""One broad genre per release, from the style tags the catalogs give (Discogs styles, Bandcamp tags, Apple
Music's genre, a pasted Style: line): House, Techno, Electro, Breaks, UK Garage and so on. Sub-styles fold
into their broad genre: deep house, tech house and minimal house are House; dub techno is Techno.

Each rule is a pattern and the genre it means. Rules are tried in order, so the more specific come first
("Electro House" is House, "Italo House" is House, "Italo-Disco" is Disco). Tags such as "Electronic" or
"Dance" say nothing and match no rule. To file something differently, change the table.
"""

import re

RULES: list[tuple[str, str]] = [
    (r"drum ?(n|and|&|'n'|’n’) ?bass|\bdnb\b|\bd&b\b|jungle|liquid funk|neurofunk", "Drum & Bass"),
    (r"\buk garage\b|speed garage|2[- ]?step|\bbassline\b|^garage$", "UK Garage"),
    (r"\bhouse\b|^ghetto|^juke house", "House"),
    (r"\btechno\b|^minimal$|^acid$|schranz|^ebm$", "Techno"),
    (r"\belectro\b|electroclash|electro[- ]funk|miami bass", "Electro"),
    (r"break ?beat|\bbreaks\b|big beat", "Breaks"),
    (r"dubstep", "Dubstep"),
    (r"\bgrime\b", "Grime"),
    (r"footwork|\bjuke\b", "Footwork"),
    (r"trance", "Trance"),
    (r"disco|boogie|\bitalo\b", "Disco"),
    (r"hardcore|gabber|happy hardcore", "Hardcore"),
    (r"ambient|\bdrone\b", "Ambient"),
    (r"downtempo|trip ?hop|chill ?out|balearic", "Downtempo"),
    (r"hip[- ]?hop|\brap\b|boom bap", "Hip-Hop"),
    (r"\bfunk\b", "Funk"),
    (r"\bsoul\b|r&b", "Soul"),
    (r"\bjazz\b", "Jazz"),
    (r"\bdub\b", "Dub"),
    (r"reggae|dancehall", "Reggae"),
    (r"\bidm\b|electronica", "Electronica"),
]
BROAD = list(dict.fromkeys(genre for _, genre in RULES))


def broad(tag: str) -> str | None:
    """The broad genre a style tag means, if any."""
    t = tag.strip().lower()
    for pattern, genre in RULES:
        if re.search(pattern, t):
            return genre
    return None


def choose(tags: list[str], weak: list[str] = ()) -> tuple[str, str]:
    """(genre, where from). `tags` are style tags (Discogs, Bandcamp, pasted); `weak` are less reliable,
    such as Apple Music's genre, and count only when the tags say nothing. The genre most tags point to
    wins; a tie goes to the one named first. ("", "") when none says anything."""
    for source, group in (("tags", tags), ("weak", weak)):
        votes: dict[str, int] = {}
        for tag in group:
            g = broad(tag)
            if g:
                votes[g] = votes.get(g, 0) + 1
        if votes:
            best = max(votes.values())
            genre = next(g for g in votes if votes[g] == best)
            return genre, source
    return "", ""
