"""The tracklist as text: Leadertape's format, links, pages pasted, and text typed by hand."""

import pytest

from leadertape.catalogs import tracklist
from leadertape.catalogs.tracklist import Unreadable


def rows(text, block=None):
    t = tracklist.parse(text)
    blocks = t.blocks if block is None else [t.blocks[block]]
    return [(r.position, r.title, r.artist or b.artist, b.album, r.time) for b in blocks for r in b.rows]


def test_the_format():
    text = """
    # Side A and B
    Artist: DJ Chupacabra
    Album: Modem
    Cat: HAWS009

    A1  Modem               5:41
    A2. Second Track (6:02)
    B1 – Another One
    B2\tU Got It
    """
    t = tracklist.parse(text)
    assert t.blocks[0].catno == "HAWS009" and t.source == "leadertape" and not t.blocks[0].whole
    assert rows(text) == [
        ("A1", "Modem", "DJ Chupacabra", "Modem", "5:41"),
        ("A2", "Second Track", "DJ Chupacabra", "Modem", "6:02"),
        ("B1", "Another One", "DJ Chupacabra", "Modem", ""),
        ("B2", "U Got It", "DJ Chupacabra", "Modem", ""),
    ]


def test_titles_that_look_like_positions_are_kept():
    text = "Artist: X\nAlbum: Y\nA Love Supreme\n99 Problems 3:30\nB2B Vibes\n1. Numbered - With a Dash 1:02:03"
    assert [r[:2] + r[4:] for r in rows(text)] == [
        ("", "A Love Supreme", ""), ("", "99 Problems", "3:30"), ("", "B2B Vibes", ""),
        ("1", "Numbered - With a Dash", "1:02:03")]


def test_every_track_numbered():
    assert [r[:2] for r in rows("Artist: X\nAlbum: Y\n01 First\n02 99 Luftballons")] == [("01", "First"), ("02", "99 Luftballons")]


def test_compilation_and_two_releases():
    text = "Album: Comp\nA1 One – First\nA2 Two - Second 4:00\nArtist: Three\nAlbum: Other EP\nB1 Third"
    assert rows(text) == [
        ("A1", "First", "One", "Comp", ""), ("A2", "Second", "Two", "Comp", "4:00"),
        ("B1", "Third", "Three", "Other EP", "")]
    assert len(tracklist.parse(text).blocks) == 2


def test_the_old_piped_form():
    assert rows("First | TEST Artist | TEST EP | 1:00\nSecond | TEST Artist | TEST EP | 0:45") == [
        ("", "First", "TEST Artist", "TEST EP", "1:00"), ("", "Second", "TEST Artist", "TEST EP", "0:45")]


def test_the_tracks_are_in_the_order_listed_wherever_a_releases_are():
    t = tracklist.parse("First | One | X | 5:00\nSecond | Two | X | 4:00\nThird | One | X | 3:00\n")
    assert [[r.title for r in b.rows] for b in t.blocks] == [["First", "Third"], ["Second"]]
    assert [r.title for r in t.rows()] == ["First", "Second", "Third"]


def test_more_header_lines_and_misspelt_ones():
    text = ("Artsit: X\nAlbm: Y\nYear: released in 1998\nGenre: Deep House\nLabel: Z Records – ZR001\n"
            "Style: Tech House, Minimal\nArt: https://img.test/a.jpg\nA1 First")
    t = tracklist.parse(text)
    b = t.blocks[0]
    assert (b.artist, b.album, b.year, b.genre, b.label, b.catno) == ("X", "Y", "1998", "Deep House", "Z Records", "ZR001")
    assert b.styles == ["Tech House", "Minimal"] and b.art == "https://img.test/a.jpg"
    assert t.notes == ["Read “Artsit” as Artist.", "Read “Albm” as Album."]


@pytest.mark.parametrize("url", [
    "https://www.discogs.com/release/123-DJ-X-Y",
    "https://www.discogs.com/de/DJ-X-Y/release/123",
    "www.discogs.com/master/45-DJ-X-Y",
    "https://musicbrainz.org/release/00000000-0000-4000-8000-000000000001",
    "musicbrainz.org/release/00000000-0000-4000-8000-000000000001",
    "https://label.bandcamp.com/album/y",
])
def test_a_link_is_the_whole_release(url):
    t = tracklist.parse(f"  {url}  \n")
    b = t.blocks[0]
    assert b.link.startswith("https://") and b.whole and not b.rows and t.tracks() == 0


def test_a_link_with_the_tracks_recorded():
    t = tracklist.parse("https://www.discogs.com/release/123\nTracks: A1, B2")
    assert t.blocks[0].only == ["A1", "B2"] and not t.blocks[0].whole
    t = tracklist.parse("Artist: X\nAlbum: Y\nLink: https://x.bandcamp.com/album/y\nA1 First\nA2 Second")
    assert t.blocks[0].link == "https://x.bandcamp.com/album/y" and len(t.blocks[0].rows) == 2 and not t.blocks[0].whole
    two = tracklist.parse("https://www.discogs.com/release/1\nhttps://www.discogs.com/release/2")
    assert [b.link[-1] for b in two.blocks] == ["1", "2"]


def test_a_link_leadertape_cant_read():
    with pytest.raises(Unreadable, match="paste it instead"):
        tracklist.parse("https://www.juno.co.uk/products/x/")
    t = tracklist.parse("Artist: X\nAlbum: Y\nhttps://www.juno.co.uk/products/x/\nA1 First")
    assert not t.blocks[0].link and "Left out the link" in t.notes[0]


DISCOGS = """DJ Chupacabra* – Modem
Label:
Haws – HAWS009
Format:
Vinyl, 12", 33 ⅓ RPM, EP
Country:
UK
Released:
Mar 4, 2019
Genre:
Electronic
Style:
Electro, Techno
Tracklist
Position\tTitle\tDuration
A1\t\tModem\t5:41
Written-By – J. Smith
A2\t\tSecond Track
Producer, Mixed By – Someone
6:02
B1\t\tAnother One\t4:30
Credits
Mastered By – Somebody
B2 Not A Track 1:00
Notes
Pressed at X.
"""


def test_a_discogs_page_pasted():
    """The title line, label, catalogue number, year and styles are read; credits, headings and the
    sections after the tracklist aren't tracks. A length after a credit line is its track's."""
    t = tracklist.parse(DISCOGS)
    b = t.blocks[0]
    assert t.source == "discogs" and b.whole
    assert (b.artist, b.album, b.label, b.catno, b.year, b.genre) == ("DJ Chupacabra*", "Modem", "Haws", "HAWS009", "2019", "Electronic")
    assert b.styles == ["Electro", "Techno"]
    assert rows(DISCOGS) == [("A1", "Modem", "DJ Chupacabra*", "Modem", "5:41"),
                             ("A2", "Second Track", "DJ Chupacabra*", "Modem", "6:02"),
                             ("B1", "Another One", "DJ Chupacabra*", "Modem", "4:30")]


# A Discogs page as it copies now (December 2026): the cover's caption and "More images" between the title
# line and the label, and no "Tracklist" heading.
COWGIRL = """Underworld – Cowgirl
Underworld - Cowgirl album cover
More images

Label:
JBO – JBO5012516, V2 – JBO5012516
Format:
Vinyl, 12", 33 ⅓ RPM, Single
Country:
UK & Europe
Released:
Aug 21, 2000
Genre:
Electronic
Style:
Progressive House
A        Cowgirl (Bedrock Mix)
Engineer [Remix] – Jon Gray
Remix – Bedrock
Remix, Producer [Additional] – John Digweed, Nick Muir
11:53
B        Cowgirl (Futureshock Mix)
Remix, Producer [Additional] – Futureshock
8:07
"""


def test_a_discogs_page_with_its_cover_s_caption_pasted():
    """The cover's caption ("… album cover") is the page's, not the release's name: the title line above it is, and
    nothing is left out. A track that happens to end "album cover" is still a track."""
    t = tracklist.parse(COWGIRL)
    b = t.blocks[0]
    assert (b.artist, b.album, b.label, b.catno, b.year) == ("Underworld", "Cowgirl", "JBO", "JBO5012516", "2000")
    assert [(r.position, r.title, r.time) for r in b.rows] == [
        ("A", "Cowgirl (Bedrock Mix)", "11:53"), ("B", "Cowgirl (Futureshock Mix)", "8:07")]
    assert t.notes == []
    assert [r.title for r in tracklist.parse("X – Y\nA1 Z - The Album Cover 3:00\nA2 Z - Album Cover\n").blocks[0].rows] \
        == ["Z - The Album Cover", "Z - Album Cover"]


def test_a_discogs_compilation_pasted():
    text = ("Various – Some Comp\nLabel:\tComp Rec – CR001\nReleased:\t2001\nTracklist\n"
            "A1\tBass Culture –\tNight Moves\t6:10\nA2\tDJ X –\tThing\t5:00\nSide B Heading\nB1\tSomeone*\tElse\t7:00\n")
    t = tracklist.parse(text)
    assert [(r.position, r.artist, r.title) for r in t.blocks[0].rows] == [
        ("A1", "Bass Culture", "Night Moves"), ("A2", "DJ X", "Thing"), ("B1", "Someone*", "Else")]
    assert t.notes == ["Left out “Side B Heading”: no position, so taken for a heading."]


def test_typed_by_hand():
    """A first line "Artist – Album" with a catalogue number in brackets, "Side A" before numbered tracks,
    lengths in brackets, in their own line or as m'ss"."""
    text = "dj chupacabra - modem (HAWS009)\nside a\n1. modem [5:41]\n2. second track\n6'02\"\nside b\n1) another one"
    b = tracklist.parse(text).blocks[0]
    assert (b.artist, b.album, b.catno, b.whole) == ("dj chupacabra", "modem", "HAWS009", False)
    assert [(r.position, r.title, r.time) for r in b.rows] == [
        ("A1", "modem", "5:41"), ("A2", "second track", "6:02"), ("B1", "another one", "")]


def test_typed_without_positions_or_lengths():
    b = tracklist.parse("X – Y (2003)\nFirst\nSecond").blocks[0]
    assert (b.artist, b.album, b.year, [r.title for r in b.rows]) == ("X", "Y", "2003", ["First", "Second"])


def test_bandcamp_title_lines():
    b = tracklist.parse("Modem\nby DJ Chupacabra\n1.\nModem\n05:41\nbuy track\n2.\nSecond\n06:02").blocks[0]
    assert (b.artist, b.album) == ("DJ Chupacabra", "Modem")
    assert [(r.position, r.title, r.time) for r in b.rows] == [("1", "Modem", "5:41"), ("2", "Second", "6:02")]


MIX = """Delmar Quist – Live at Ferric
0:00 Halden Ross – Tannoy
5:48 Mira Okonjo – Glass Elevator
12:09 Halden Ross – Quiet Hours
18:11 Tessel & Vane – Night Bus
"""


def starts(text):
    [b] = tracklist.parse(text).blocks
    return [(r.starts, r.position, r.artist, r.title, r.time) for r in b.rows]


def test_a_mix_with_the_time_each_track_starts():
    t = tracklist.parse(MIX)
    assert (t.blocks[0].artist, t.blocks[0].album, t.notes) == ("Delmar Quist", "Live at Ferric", [])
    assert starts(MIX) == [("0:00", "", "Halden Ross", "Tannoy", ""), ("5:48", "", "Mira Okonjo", "Glass Elevator", ""),
                           ("12:09", "", "Halden Ross", "Quiet Hours", ""), ("18:11", "", "Tessel & Vane", "Night Bus", "")]
    assert tracklist.describe(t) == ["Delmar Quist – Live at Ferric: 4 tracks, each with the time it starts"]
    # From an hour, with a length, in a table's columns, and one who's by the mix's own artist; and with no first line.
    assert starts("X – Y\n0:00\tHalden Ross\tTannoy\t5:48\n1:02:03 Interlude\n1:09:00 X – Last\n") == [
        ("0:00", "", "Halden Ross", "Tannoy", "5:48"), ("1:02:03", "", "", "Interlude", ""), ("1:09:00", "", "", "Last", "")]
    assert starts(MIX.split("\n", 1)[1]) == starts(MIX)
    assert starts("Live at Ferric\n" + MIX.split("\n", 1)[1]) == starts(MIX)          # (a name on its own is the mix's)


def test_a_length_stays_at_the_end_of_a_line():
    assert starts("A1 Artist – Title 5:48") == [("", "A1", "Artist", "Title", "5:48")]
    assert starts("X – Y\n4:33  5:00\nOther 3:00") == [("", "", "", "4:33", "5:00"), ("", "", "", "Other", "3:00")]


@pytest.mark.parametrize("was, now, says", [
    ("12:09", "2:09", "2:09 comes after 5:48"),
    ("12:09", "5:48", "5:48 comes after 5:48"),
    ("0:00", "0:30", "the first is 0:30, not 0:00"),
])
def test_times_that_cant_be_start_times_are_asked_about(was, now, says):
    """They're not read as start times, nor as anything else, till the person says what they are."""
    text = "# mine\n" + MIX.replace(was, now).replace("18:11", "\n18:11")
    with pytest.raises(Unreadable, match=f"These look like start times, but {says}") as e:
        tracklist.parse(text)
    *lengths, without = e.value.question.answers
    left = tracklist.answered(text, without)
    assert left.startswith("# mine\nDelmar Quist") and "\n\nTessel & Vane – Night Bus" in left and not any(c.isdigit() for c in left)
    assert bool(lengths) == (was == "0:00")                      # (nothing is 0:00 long)
    if lengths:
        [b] = tracklist.parse(tracklist.answered(text, lengths[0])).blocks
        assert [(r.starts, r.time) for r in b.rows] == [("", "0:30"), ("", "5:48"), ("", "12:09"), ("", "18:11")]


def test_a_time_on_some_lines_only_is_part_of_the_title():
    """And never a track's position ("5:48 Mira" was the 5th, by "48 Mira")."""
    t = tracklist.parse("Artist: X\nAlbum: Y\n7:30 News\nOther\n")
    assert [(r.position, r.title, r.starts) for r in t.blocks[0].rows] == [("", "7:30 News", ""), ("", "Other", "")]
    assert t.notes == ["“7:30 News” starts with a time, read as part of its title: in a mix's list, every track has the time it starts."]
    t = tracklist.parse(MIX.replace("5:48 ", ""))
    assert t.blocks[0].album == "Live at Ferric" and not t.blocks[0].mix and t.notes[0].startswith("3 tracks start with a time")
    assert [r.position for r in tracklist.parse("X – Y\n1: One\n2: Two").blocks[0].rows] == ["1", "2"]


@pytest.mark.parametrize("text, problem", [
    (MIX + "Album: Other\nA1 Z – One\n", "a mix in a rip of its own"),
    ("", "empty"),
    ("1. Modem 5:41\n2. Second 6:02", "Line 1 has no artist"),
    ("Album: Comp\nA1 No Artist Here", "Line 2 has no artist"),
    ("Artist: X\nAlbum: Y", "no tracks"),
    ("Modem\n1. Modem 5:41", "the artist or the album"),
    ("Modem\nDJ Chupacabra\n1. Modem 5:41", "Which is the artist and which the album"),
    ("just some words", "No tracks or release link"),
])
def test_unreadable(text, problem):
    with pytest.raises(Unreadable, match=problem):
        tracklist.parse(text)


# --- a record that isn't released, and a list that isn't looked up ------------------------------------------------

@pytest.mark.parametrize("text, count, says", [
    ("Lookup: none", None, "Not released: its tracks, found from the gaps in the recording"),
    ("Lookup: none\nCount: 4", 4, "Not released: 4 tracks, found from the gaps in the recording"),
    ("count: 1 track\n# a mix\nLook up: No", 1, "Not released: 1 track, found from the gaps in the recording"),
    ("Artist: TEST Artist\nAlbum: TEST White\nLookup: none\nTrack count: 12", 12,
     "TEST Artist – TEST White: 12 tracks, found from the gaps in the recording"),
    ("TEST Artist – TEST White\nLookup: none\nCount: 2", 2, "TEST Artist – TEST White: 2 tracks, found from the gaps in the recording"),
])
def test_not_released(text, count, says):
    t = tracklist.parse(text)
    assert (t.not_released, t.lookup, t.count, t.tracks(), t.notes) == (True, False, count, 0, [])
    assert tracklist.describe(t) == [says]


def test_a_list_that_isnt_looked_up():
    """It needs no artist, as nothing's looked up by it."""
    t = tracklist.parse("TEST Artist – TEST Dubplate\nLookup: none\nA1 One 3:00\nB1 Two")
    assert (t.lookup, t.not_released, tracklist.describe(t)) == (False, False, ["TEST Artist – TEST Dubplate: 2 tracks"])
    t = tracklist.parse("Lookup: none\nA1 One 3:00\nB1 Two")
    assert (t.lookup, t.not_released, [r.title for r in t.blocks[0].rows]) == (False, False, ["One", "Two"])
    assert tracklist.parse("TEST Artist – TEST EP\nLookup: yes\nA1 One").lookup


@pytest.mark.parametrize("text, note", [
    ("X – Y\nLookup: none\nCount: 4\nA1 One\nA2 Two", "Left out “Count: 4”: the tracks are listed."),
    ("X – Y\nLookup: maybe\nA1 One\nA2 Two", "Left out “Lookup: maybe”: it says “none”, or nothing."),
    ("Lookup: none\nCount: lots", "Left out “Count: lots”: it isn't a number of tracks, 1 to 99."),
    ("Lookup: none\nCount: 0", "Left out “Count: 0”: it isn't a number of tracks, 1 to 99."),
    ("https://www.discogs.com/release/9\nCount: 4", "Left out “Count: 4”: the release says how many there are."),
    ("https://www.discogs.com/release/9\nLookup: none", "A link is read, whatever “Lookup:” says."),
])
def test_a_lookup_or_a_count_that_says_nothing(text, note):
    assert tracklist.parse(text).notes == [note]


def test_the_words_near_them_mean_what_they_did():
    """`Released:` is the year, and `Tracks:` which of a release's tracks were recorded; and a track can be called either of
    theirs."""
    b = tracklist.parse("X – Y\nReleased: 2019\nA1 One").blocks[0]
    assert (b.year, [r.title for r in b.rows]) == ("2019", ["One"])
    t = tracklist.parse("https://www.discogs.com/release/9\nTracks: A1, B2")
    assert (t.blocks[0].only, t.count, t.lookup) == (["A1", "B2"], None, True)
    t = tracklist.parse("X – Y\nLookup\t3:00\nCount\t4:10")
    assert ([(r.title, r.time) for r in t.blocks[0].rows], t.lookup, t.count) == ([("Lookup", "3:00"), ("Count", "4:10")], True, None)


@pytest.mark.parametrize("text, problem", [
    ("Count: 4", "“Count:” is for a record that isn't released: add a “Lookup: none” line"),
    ("Lookup: none\nTracks: 4", "For how many there are, write “Count: 4”"),
])
def test_half_of_not_released(text, problem):
    with pytest.raises(Unreadable, match=problem):
        tracklist.parse(text)


def test_describe():
    t = tracklist.parse("https://www.discogs.com/release/9\n" + DISCOGS)
    assert tracklist.describe(t) == [
        "DJ Chupacabra* – Modem: 3 tracks, looked up on Discogs release 9 "
        "(the whole release; the recording shows which are on it)"]
    assert tracklist.describe(tracklist.parse(DISCOGS)) == [
        "DJ Chupacabra* – Modem: 3 tracks (the whole release; the recording shows which are on it)"]


@pytest.mark.parametrize("url,kind", [
    ("https://label.bandcamp.com/album/y", "bandcamp"),
    ("label.bandcamp.com/album/y", "bandcamp"),
    ("https://LABEL.Bandcamp.com/track/y", "bandcamp"),
    ("https://bandcamp.com/EOTW", "bandcamp"),
    ("https://label.bandcamp.com:443/album/y", "bandcamp"),
    ("https://records.example/album/y", "bandcamp"),                # a label's own domain: Bandcamp's page shape
    ("https://example.com/?ref=bandcamp.com", None),                # "bandcamp.com" in it, not its host
    ("https://notbandcamp.com/x", None),
    ("https://bandcamp.com.example.net/x", None),
    ("https://bandcamp.com@example.net/x", None),
])
def test_a_link_is_bandcamps_by_its_host(url, kind):
    from leadertape.catalogs import links
    assert links.kind(url) == kind
