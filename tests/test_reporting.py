"""The report: gathered as data, and written out from it as the Markdown beside the files."""

from leadertape import clean, pipeline, reporting
from leadertape.clean import TrackCleanStats
from leadertape.reporting import ReportCleanup, ReportData, ReportRelease, ReportTrack

from conftest import offline


def track(**given) -> ReportTrack:
    t = dict(artist="TEST Artist", title="First", files=["TEST Artist - First.mp3"], formats=["MP3"], folder=None,
             release=0, number=1, position="A1", starts_at="0:01.000", length="1:00", vs_release=0.5, cleanup=None,
             lufs_before=None, lufs_after=None, gain=0.0, limiting_db=None, limiter=None, cap_hit=False, true_peak=-1.0)
    return ReportTrack(**{**t, **given})


def report(**given) -> ReportData:
    r = dict(recording="TEST recording.aif", dry_run=False, out_dir="/out/Vinyl Rips", making="MP3 (320 kbps)",
             usual=True, subfolders=False, as_recorded=False,
             releases=[ReportRelease("TEST Artist", "TEST EP", "1996", "Techno", 2)], tracks=[track()], cleanup=None,
             eq=None, to_check=[], splits_to_check=[], notes=[], unrecorded=[], all_clear=reporting.ALL_CLEAR,
             closing=[reporting.UNMODIFIED])
    return ReportData(**{**r, **given})


def test_the_markdown_of_a_plain_rip():
    assert reporting.markdown(report()) == """# Leadertape: TEST recording.aif

Files are in `/out/Vinyl Rips`.

| File | Release | # | Year | Genre | Starts at | Length | vs release |
|---|---|---|---|---|---|---|---|
| TEST Artist - First.mp3 | TEST EP | 1/2 (A1) | 1996 | Techno | 0:01.000 | 1:00 | +0.5s |

Every track change had a clear gap, and nothing looks cut off or out of place.

The original recording was not modified (checksum verified).
"""


def test_the_markdown_of_everything_at_once():
    cleaned = TrackCleanStats(removed_db=-41.2, repairs_per_min=12.4, on_hits_pct=8.0, hf_change_db=-0.42, lf_change_db=0.0)
    two = dict(files=["TEST Artist - First.mp3", "TEST Artist - First.aiff"], formats=["MP3", "AIFF"], folder="MP3",
               lufs_before=-13.1, lufs_after=-9.5, gain=3.6, true_peak=-1.0)
    r = report(
        usual=False, subfolders=True, making="MP3 (320 kbps) and AIFF (24-bit)",
        tracks=[track(**two, cleanup=cleaned, limiter="ffmpeg alimiter", limiting_db=1.2, cap_hit=True),
                track(**{**two, "files": [], "formats": [], "folder": None}, title="Second", number=None, position="",
                      vs_release=None)],
        cleanup=ReportCleanup(steps=["derumble"], cleaned=True, loud=True, peak_format="MP3", measured=True),
        eq="EQ: bell +2.0 dB at 3.0 kHz (Q 1.0)", to_check=["Listen to Second."], splits_to_check=["After First?"],
        notes=["A note."], unrecorded=["B2 Third"], all_clear=None,
        closing=["Started at 0:00.500; everything before it was ignored.", reporting.UNMODIFIED])
    text = reporting.markdown(r)
    assert "Made as MP3 (320 kbps) and AIFF (24-bit), each format in its own folder.\n" in text
    assert "| MP3/TEST Artist - First (MP3, AIFF) | TEST EP | 1/2 (A1) |" in text
    assert "| TEST Artist - Second | TEST EP | ? | 1996 | Techno | 0:01.000 | 1:00 | unknown |" in text
    assert ("| TEST Artist - First.mp3 | -41 dB | 12 | 8% | -0.4 dB | +0.0 dB | -13.1 → -9.5 | +3.6 dB | "
            "≈1.2 dB (ffmpeg alimiter) (cap reached) | -1.0 dBTP |") in text
    assert "| Second | not cleaned |  |  |  |  | -13.1 → -9.5 | +3.6 dB | none | -1.0 dBTP |" in text
    order = ["## Cleanup and volume", "## EQ", "- EQ: bell +2.0 dB at 3.0 kHz (Q 1.0), on every track",
             "## Check these", "## Track changes to check", "## Notes",
             "## Tracks on these releases that weren't recorded", "- B2 Third", "Started at 0:00.500",
             reporting.UNMODIFIED]
    at = [text.index(s) for s in order]
    assert at == sorted(at)
    assert reporting.ALL_CLEAR not in text


def test_a_rip_made_with_a_limiter_no_longer_used_still_has_its_report(job):
    """Rips made before 7 Dec 2026 were limited by the limiter plugin (or pedalboard's limiter), and their plans say so: their
    reports name it, as one from a limiter Leadertape doesn't know names it as saved, rather than failing."""
    plan = pipeline.analyse(job, offline())
    for it, limiter in zip(plan.items, ("plugin", "vinylrip")):
        it.limiter, it.limiting_db = limiter, 1.5
    r = reporting.gather(plan, dry_run=False)
    assert [t.limiter for t in r.tracks] == ["a limiter plugin", "Leadertape's true-peak limiter"]     # (its old name)
    assert clean.limiter_name("something else") == "something else"
    assert reporting.markdown(r).startswith("# Leadertape: ")      # and it writes out


def test_a_dry_run_lists_the_planned_files(job):
    plan = pipeline.analyse(job, offline())
    r = reporting.gather(plan, dry_run=True)
    assert r.dry_run and [t.files for t in r.tracks] == [["TEST Artist - First.mp3"], ["TEST Artist - Second.mp3"]]
    assert r.cleanup is None and r.usual and r.closing == [reporting.UNMODIFIED]
    text = reporting.markdown(r)
    assert "Dry run: nothing was encoded. These are the planned files." in text
    assert text == pipeline.render_report(plan, dry_run=True)
