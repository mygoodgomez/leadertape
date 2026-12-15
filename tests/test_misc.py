import numpy as np
import pytest

from leadertape import LeadertapeError, discogs, inputs, matching, metadata, tagging


@pytest.mark.parametrize("text,seconds", [
    ("0:09:322", 9.322), ("0:09.322", 9.322), ("9.322", 9.322), ("6:30", 390), ("1:02:03", 3723),
])
def test_parse_time(text, seconds):
    assert inputs.parse_time(text) == pytest.approx(seconds)


def test_parse_time_rejects_junk():
    with pytest.raises(LeadertapeError):
        inputs.parse_time("abc")


def test_recording_date_from_name(tmp_path):
    f = tmp_path / "1-Audio 0001 [2026-12-03 105035].aif"
    f.write_bytes(b"")
    assert inputs.recording_date(f) == "2026-12-03"


def test_safe_filename():
    assert tagging.safe_filename("AC/DC - What? Now: Live") == "AC-DC - What- Now- Live"


def test_discogs_names_and_durations():
    assert discogs.clean_artist("Martinez (2)") == "Martinez"
    assert discogs.clean_artist("DJ Koze*") == "DJ Koze"
    assert discogs.parse_duration("6:30") == 390
    assert discogs.parse_duration("") is None
    assert discogs.release_id_from_url("https://www.discogs.com/release/12345-Artist-Title") == 12345
    assert discogs.release_id_from_url("https://www.discogs.com/master/999-x") is None


def test_title_matching():
    tracks = [metadata.Track(1, "Memory Access (Angel D’lite Remix)", "Framboisier", 325),
              metadata.Track(2, "Neuro System", "Framboisier", 344)]
    assert metadata.best_title_match("Memory Access (Angel D'lite Remix)", tracks).number == 1
    assert metadata.best_title_match("Something Else", tracks) is None
    assert metadata.album_base("Yard Club - EP") == "Yard Club"
    assert metadata.album_base("Coin-Op - Single") == "Coin-Op"


def test_locate_finds_a_clip():
    rng = np.random.default_rng(1)
    sr = 8000
    # 'music': noise whose spectrum changes every 0.25 s
    blocks = [rng.normal(0, 1, sr // 4) * rng.uniform(0.1, 1) for _ in range(4 * 120)]
    filt = [np.convolve(b, np.ones(rng.integers(1, 12)) / 6, mode="same") for b in blocks]
    rec = np.concatenate(filt).astype(np.float32)
    clip = rec[50 * sr:80 * sr] * 0.3          # quieter copy: gain shouldn't matter
    m = matching.locate(matching.features(rec), clip)
    assert m.score > 0.9
    assert m.time == pytest.approx(50, abs=0.1)


@pytest.mark.parametrize("raw,artist,expect", [
    ("A1 Asphalt DJ - Subline", "Asphalt DJ", ("A1", "Asphalt DJ", "Subline")),
    ("B2. Gaze", "Asphalt DJ", ("B2", "Asphalt DJ", "Gaze")),
    ("Subline", "Asphalt DJ", ("", "Asphalt DJ", "Subline")),
    ("Other Artist - Remix Title", "Asphalt DJ", ("", "Asphalt DJ", "Other Artist - Remix Title")),
    ("All Night - Long", "Some DJ", ("", "Some DJ", "All Night - Long")),
])
def test_split_bandcamp_title(raw, artist, expect):
    assert metadata.split_bandcamp_title(raw, artist) == expect


def test_webbuild_reinstalls_when_the_lockfile_changes(tmp_path):
    import os

    from leadertape.server import webbuild

    assert webbuild.needs_install(tmp_path)                      # no node_modules yet
    (tmp_path / "node_modules").mkdir()
    installed = tmp_path / "node_modules" / ".package-lock.json"
    installed.write_text("{}")
    lock = tmp_path / "package-lock.json"
    lock.write_text("{}")
    os.utime(lock, (1000, 1000))
    os.utime(installed, (2000, 2000))
    assert not webbuild.needs_install(tmp_path)                  # installed after the lockfile
    os.utime(lock, (3000, 3000))
    assert webbuild.needs_install(tmp_path)                      # a dependency changed since


@pytest.mark.parametrize("token,says", [(None, "needs a token"), ("abc", "rejected the token. Check it in Settings"),
                                        ("app", "turned Leadertape's key away. Make a free one")])
def test_discogs_401_says_whether_a_token_was_sent(monkeypatch, tmp_path, token, says):
    import urllib.error
    import urllib.request

    def refuse(req, **kw):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    if token == "app":                      # no token, but Leadertape's own key, turned away
        (tmp_path / "app.json").write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
        monkeypatch.setenv("LEADERTAPE_DISCOGS_APP", str(tmp_path / "app.json"))
        monkeypatch.delenv("DISCOGS_TOKEN", raising=False)
    elif token:
        monkeypatch.setenv("DISCOGS_TOKEN", token)
    else:
        monkeypatch.delenv("DISCOGS_TOKEN", raising=False)
    with pytest.raises(LeadertapeError, match=says):
        discogs.get_release(249504)


def test_where_leadertape_keeps_its_own_things(monkeypatch, tmp_path):
    """Installed, Leadertape's own things are where a Mac keeps an app's: rips, settings, the LAN key and the
    Discogs token in Application Support, the cache and the listening slices in Caches. In a checkout they're in
    the repo, as before. The recordings and the files made aren't Leadertape's own, and stay in ~/Music. Each
    variable still moves its place, wherever Leadertape runs from."""
    from conftest import REAL_WORK
    from leadertape import paths
    monkeypatch.setattr(paths, "_work", REAL_WORK)
    for name in ("HOME", "CACHE", "ENV"):
        monkeypatch.delenv(f"LEADERTAPE_{name}")
    monkeypatch.setenv("HOME", str(tmp_path))

    monkeypatch.setattr(paths, "in_checkout", lambda: False)
    support, caches, music = (tmp_path / "Library/Application Support/Leadertape", tmp_path / "Library/Caches/Leadertape",
                              tmp_path / "Music/Leadertape")
    assert (paths.home(), paths.jobs(), paths.settings_file(), paths.env_file()) == (
        support, support / "jobs", support / "settings.json", support / ".env")
    assert (paths.cache(), paths.previews()) == (caches, caches / "previews")
    assert (paths.recordings(), paths.files(), paths.to_process()) == (
        music / "Raw Recordings", music / "Processed Rips", music / "to-process")

    monkeypatch.setattr(paths, "in_checkout", lambda: True)
    repo = paths.CHECKOUT
    assert (paths.home(), paths.cache(), paths.previews(), paths.env_file()) == (
        repo / "data", repo / "data/cache", repo / "data/cache/previews", repo / ".env")
    assert (paths.recordings(), paths.files(), paths.to_process()) == (
        repo / "recordings", repo / "output", repo / "to-process")

    for in_checkout in (True, False):
        monkeypatch.setattr(paths, "in_checkout", lambda: in_checkout)
        for name in ("HOME", "CACHE", "ENV"):
            monkeypatch.setenv(f"LEADERTAPE_{name}", f"~/elsewhere/{name.lower()}")
        assert (paths.home(), paths.cache(), paths.previews(), paths.env_file()) == (
            tmp_path / "elsewhere/home", tmp_path / "elsewhere/cache", tmp_path / "elsewhere/cache/previews",
            tmp_path / "elsewhere/env")


@pytest.mark.parametrize("says_its_length", [True, False])
def test_a_download_past_the_cap_is_refused_and_not_tried_again(monkeypatch, says_its_length):
    import io
    import urllib.request

    asked = []

    class Answer(io.BytesIO):
        def __init__(self):
            super().__init__(b"x" * (metadata.MAX_DOWNLOAD + 10))
            self.headers = {"Content-Length": str(metadata.MAX_DOWNLOAD + 10)} if says_its_length else {}

        def read(self, n=-1):
            asked.append(n)
            return super().read(n)

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, **kw: Answer())
    with pytest.raises(metadata.TooBig, match=r"more than 50 MB"):
        metadata.fetch("https://img.test/huge.jpg")
    # Told the length, nothing's read; otherwise no more than the cap and a byte; and never a second time.
    assert asked == ([] if says_its_length else [metadata.MAX_DOWNLOAD + 1])


def test_a_download_within_the_cap_is_read_whole(monkeypatch):
    import io
    import urllib.request

    class Answer(io.BytesIO):
        headers = {"Content-Length": "4"}
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, **kw: Answer(b"TEST"))
    assert metadata.fetch("https://img.test/a.jpg") == b"TEST"
