"""The text tracklist format."""

import pytest

from vinylrip import tracklist
from vinylrip.tracklist import Unreadable


def simple(text):
    return [(r["position"], r["title"], r["artist"], r["album"], r["time"]) for r in tracklist.parse(text)["tracks"]]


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
    a = tracklist.parse(text)
    assert a["catalog_number"] == "HAWS009" and a["source_app"] == "other"
    assert simple(text) == [
        ("A1", "Modem", "DJ Chupacabra", "Modem", "5:41"),
        ("A2", "Second Track", "DJ Chupacabra", "Modem", "6:02"),
        ("B1", "Another One", "DJ Chupacabra", "Modem", ""),
        ("B2", "U Got It", "DJ Chupacabra", "Modem", ""),
    ]


def test_titles_that_look_like_positions_are_kept():
    text = "Artist: X\nAlbum: Y\nA Love Supreme\n99 Problems 3:30\nB2B Vibes\n1. Numbered - With a Dash 1:02:03"
    assert [r[:2] + r[4:] for r in simple(text)] == [
        ("", "A Love Supreme", ""), ("", "99 Problems", "3:30"), ("", "B2B Vibes", ""),
        ("1", "Numbered - With a Dash", "1:02:03")]


def test_every_track_numbered():
    assert [r[:2] for r in simple("Artist: X\nAlbum: Y\n01 First\n02 99 Luftballons")] == [("01", "First"), ("02", "99 Luftballons")]


def test_compilation_and_two_releases():
    text = "Album: Comp\nA1 One – First\nA2 Two - Second 4:00\nArtist: Three\nAlbum: Other EP\nB1 Third"
    assert simple(text) == [
        ("A1", "First", "One", "Comp", ""), ("A2", "Second", "Two", "Comp", "4:00"),
        ("B1", "Third", "Three", "Other EP", "")]


def test_the_old_piped_form():
    assert simple("First | TEST Artist | TEST EP | 1:00\nSecond | TEST Artist | TEST EP | 0:45") == [
        ("", "First", "TEST Artist", "TEST EP", "1:00"), ("", "Second", "TEST Artist", "TEST EP", "0:45")]


@pytest.mark.parametrize("text, problem", [
    ("", "empty"),
    ("1. Modem 5:41\n2. Second 6:02", "Artist: and Album:"),          # copied from a page: Claude reads it
    ("Album: Comp\nA1 No Artist Here", "Line 2 has no artist"),
    ("Artist: X\nAlbum: Y", "no tracks"),
])
def test_unreadable(text, problem):
    with pytest.raises(Unreadable, match=problem):
        tracklist.parse(text)
