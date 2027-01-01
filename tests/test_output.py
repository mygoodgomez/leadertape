"""What's made: each format at its bit depth, rate and tags; the level; the names; files left behind; the
cue sheet beside the recording."""

import dataclasses
import json
import os
import shutil
import struct
import subprocess
from pathlib import Path

import mutagen
import numpy as np
import pytest

from leadertape import LeadertapeError, cli
from leadertape.rip import archive, migrate, output, pipeline, tagging
from leadertape.rip.output import OutputSpec
from leadertape.rip.plan import Plan
from leadertape.sound import audio

from conftest import make_recording, offline


def stream(path):
    """(codec, sample rate, bit depth) as ffprobe reads them."""
    info = audio.probe(path)
    return info["codec"], info["sample_rate"], info["bits"]


def samples(path, fmt="s32le", channels=2):
    """The file's samples, as ffmpeg decodes them, at their own rate."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", fmt, "-ac", str(channels), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, {"s32le": np.int32, "s16le": np.int16, "f32le": np.float32}[fmt]).reshape(-1, channels)


def cover(tmp_path):
    art = tmp_path / "TEST cover.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=64x64", "-frames:v", "1", str(art)],
                   check=True)
    return art


# --- each format ---------------------------------------------------------------------------------------------

CODECS = {"mp3": "mp3", "aiff": {16: "pcm_s16be", 24: "pcm_s24be"}, "wav": {16: "pcm_s16le", 24: "pcm_s24le"},
          "flac": "flac", "alac": "alac"}


@pytest.mark.parametrize("fmt", list(output.FORMATS))
@pytest.mark.parametrize("bits, rate", [(24, 96000), (16, 44100)])
def test_each_format_has_its_codec_depth_rate_and_tags(tmp_path, fmt, bits, rate):
    """Read back with ffprobe and mutagen: the codec, the real bit depth (ffmpeg's FLAC encoder can write 32 bits
    where 24 were meant), the rate (an MP3 at most 48 kHz), and every tag and the cover, in the format's own fields."""
    src = tmp_path / "TEST rendered.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1:sample_rate=96000",
                    "-ac", "2", "-c:a", "pcm_f32le", str(src)], check=True)
    f = output.FORMATS[fmt]
    dest = tmp_path / f"TEST Artist - Title{f.ext}"
    tags = tagging.Tags(title="Title", artist="TEST Artist", album_artist="TEST Various", album="TEST EP", number=2,
                        total=4, year="1996", genre="Techno", art=cover(tmp_path))
    out_rate = audio.mp3_rate(rate) if fmt == "mp3" else rate
    audio.encode(src, dest, f, sample_rate=out_rate, bits=bits, metadata=tagging.ffmpeg_metadata(tags), duration=1.0,
                 fade_in=0.1, fade_out=0.1)
    tagging.write(dest, tags)

    codec, got_rate, got_bits = stream(dest)
    want = CODECS[fmt][bits] if isinstance(CODECS[fmt], dict) else CODECS[fmt]
    assert (codec, got_rate) == (want, 48000 if fmt == "mp3" and rate == 96000 else rate)
    assert got_bits == (None if fmt == "mp3" else bits)
    m = mutagen.File(dest)
    if fmt == "flac":
        assert m.info.bits_per_sample == bits
        assert {k: m[k] for k in ("title", "artist", "albumartist", "album", "tracknumber", "tracktotal", "date", "genre")} == {
            "title": ["Title"], "artist": ["TEST Artist"], "albumartist": ["TEST Various"], "album": ["TEST EP"],
            "tracknumber": ["2"], "tracktotal": ["4"], "date": ["1996"], "genre": ["Techno"]}
        assert m.pictures[0].type == 3 and m.pictures[0].data == tags.art.read_bytes()
        assert "encoder" not in m                       # ffmpeg's own tag is cleared
    elif fmt == "alac":
        assert m.info.bits_per_sample == bits
        assert (m["\xa9nam"], m["\xa9ART"], m["aART"], m["\xa9alb"], m["trkn"], m["\xa9day"], m["\xa9gen"]) == (
            ["Title"], ["TEST Artist"], ["TEST Various"], ["TEST EP"], [(2, 4)], ["1996"], ["Techno"])
        assert bytes(m["covr"][0]) == tags.art.read_bytes()
    else:                                               # ID3: in the MP3, and in AIFF's and WAV's ID3 chunk
        t = m.tags
        assert (t["TIT2"].text, t["TPE1"].text, t["TPE2"].text, t["TALB"].text, t["TRCK"].text, t["TCON"].text) == (
            ["Title"], ["TEST Artist"], ["TEST Various"], ["TEST EP"], ["2/4"], ["Techno"])
        assert str(t["TDRC"].text[0]) == "1996" and t.version[:2] == (2, 3)
        # The year is in the file twice, in 2.3's own frame and in 2.4's: mutagen reads either as TDRC, so the
        # file's own bytes say which are there.
        raw = dest.read_bytes()
        for frame in (b"TYER", b"TDRC"):
            i = raw.find(frame + b"\x00\x00\x00")            # the frame's name, then its size in four bytes
            assert i > 0, frame
            body = raw[i + 10:i + 10 + raw[i + 7]]
            assert body[0] == 1 and body[1:].decode("utf-16").rstrip("\0") == "1996", frame     # 2.3's text is UTF-16
        assert t.getall("APIC")[0].data == tags.art.read_bytes()
    if fmt == "wav":
        head = dest.read_bytes()[:400]
        # A plain PCM header (some players refuse WAVE_FORMAT_EXTENSIBLE), and RIFF INFO for apps that read only that.
        i = head.find(b"fmt ")
        assert struct.unpack("<IH", head[i + 4:i + 10]) == (16, 1)
        assert (head[i + 24:i + 28] == b"JUNK") == (bits == 24)    # the rewritten 24-bit header keeps its size
        for chunk, value in ((b"INAM", b"Title"), (b"IART", b"TEST Artist"), (b"IPRD", b"TEST EP"), (b"IGNR", b"Techno")):
            j = head.find(chunk)
            assert j > 0 and head[j + 8:j + 8 + len(value)] == value


def test_16_bit_is_dithered(tmp_path):
    """A −90 dBFS sine is about one 16-bit step tall: truncated, it'd be a square-ish wave of three values. Dithered
    (TPDF), it's noise, and averaged over many cycles the sine comes back, the right size: no steps."""
    sr, f0, secs = 48000, 1000, 4
    t = np.arange(sr * secs) / sr
    sine = (10 ** (-90 / 20) * np.sin(2 * np.pi * f0 * t)).astype(np.float32)
    src = tmp_path / "TEST quiet.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(src)], input=sine.tobytes(), check=True)
    for fmt in ("aiff", "flac"):
        dest = tmp_path / f"TEST quiet{output.FORMATS[fmt].ext}"
        audio.encode(src, dest, output.FORMATS[fmt], sample_rate=sr, bits=16)
        x = samples(dest, "s16le", 1)[:, 0].astype(float)
        assert len(np.unique(x)) >= 5                                  # noise, not three levels
        cycles = x[: len(x) // (sr // f0) * (sr // f0)].reshape(-1, sr // f0).mean(axis=0)
        want = sine[: sr // f0] * 32768
        assert np.corrcoef(cycles, want)[0, 1] > 0.95
        assert np.std(cycles) == pytest.approx(np.std(want), rel=0.15)


@pytest.mark.parametrize("quality, kbps", [("320", 320), ("256", 256), ("192", 192), ("v0", None)])
def test_mp3_qualities(tmp_path, quality, kbps):
    """320, 256 and 192 kbps are constant bit rates; V0 is variable."""
    sr = 44100
    t = np.arange(sr * 2) / sr
    noise = np.random.default_rng(1).normal(0, 0.1, t.size)          # something to spend the bits on
    x = np.stack([0.3 * np.sin(2 * np.pi * 440 * t) + noise] * 2, axis=1).astype("float32")
    src, dest = tmp_path / "src.wav", tmp_path / "out.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "2", "-i", "pipe:0",
                    "-c:a", "pcm_f32le", str(src)], input=x.tobytes(), check=True)
    audio.encode(src, dest, output.FORMATS["mp3"], sample_rate=sr, mp3=quality)
    info = mutagen.File(dest).info
    if kbps:
        assert info.bitrate == pytest.approx(kbps * 1000, abs=50) and info.bitrate_mode != mutagen.mp3.BitrateMode.VBR
    else:
        assert info.bitrate_mode == mutagen.mp3.BitrateMode.VBR
    assert output.OutputSpec(formats=["mp3"], mp3=quality).check().describe() == f"MP3 ({output.MP3_QUALITIES[quality]})"


# --- through a rip -------------------------------------------------------------------------------------------

def test_with_nothing_set_a_rip_makes_the_mp3s_it_always_has(job):
    plan = pipeline.analyse(job, offline())
    assert plan.options.output == OutputSpec() and plan.out_dir == job.out_root / "TEST Artist - TEST EP"
    out = pipeline.render(plan)
    assert sorted(p.name for p in out.iterdir()) == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3",
                                                     "TEST Artist - TEST EP - Leadertape report.md"]
    m = mutagen.File(out / "TEST Artist - First.mp3")
    assert m.info.bitrate == 320000 and m.info.bitrate_mode != mutagen.mp3.BitrateMode.VBR and m.tags.version[:2] == (2, 3)
    peak = audio.peak_db(plan.recording, plan.offset + plan.items[0].segment.cut_start,
                         plan.offset + plan.items[0].segment.cut_end)
    assert plan.items[0].gain == pytest.approx(audio.PEAK_TARGET_DB - peak, abs=0.01)
    assert "| TEST Artist - First.mp3 |" in plan.report_file.read_text()


def test_several_formats_each_in_its_folder(job):
    job.output = OutputSpec(formats=["mp3", "aiff"], bits=16, rate="44100", name="{position} {artist} - {title}")
    plan = pipeline.analyse(job, offline())
    out = pipeline.render(plan)
    aiffs, mp3s = sorted((out / "AIFF").iterdir()), sorted((out / "MP3").iterdir())
    assert [p.name for p in aiffs] == ["TEST Artist - First.aiff", "TEST Artist - Second.aiff"]   # no positions: dropped
    assert [p.name for p in mp3s] == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"]
    assert stream(aiffs[0]) == ("pcm_s16be", 44100, 16) and stream(mp3s[0])[:2] == ("mp3", 44100)
    assert plan.items[0].file == mp3s[0] and plan.items[0].files == {"mp3": mp3s[0], "aiff": aiffs[0]}
    report = plan.report_file.read_text()
    assert "Made as MP3 (320 kbps) and AIFF (16-bit, dithered, 44.1 kHz), each format in its own folder." in report
    assert "| TEST Artist - First (MP3, AIFF) |" in report


def test_as_recorded_keeps_the_samples(job):
    """At 24-bit from a 24-bit recording, the samples between the fades are the recording's, exactly."""
    job.output = OutputSpec(formats=["aiff", "flac"], level="as-recorded")
    plan = pipeline.analyse(job, offline())
    pipeline.render(plan)
    sr = plan.info["sample_rate"]
    rec = samples(plan.recording)
    for it in plan.items:
        assert it.gain == 0.0
        seg = it.segment
        start = round((plan.offset + seg.cut_start) * sr)
        inner = slice(int((seg.music_start - seg.cut_start + 0.05) * sr), int((seg.music_end - seg.cut_start - 0.05) * sr))
        for f in it.files.values():
            got = samples(f)
            assert len(got) == pytest.approx(round(seg.file_length * sr), abs=2)
            # ffmpeg seeks to within a sample: find which, then every sample matches.
            shift = next((k for k in range(-2, 3) if np.array_equal(got[inner][:1000], rec[start + k:][inner][:1000])), None)
            assert shift is not None, f.name
            assert np.array_equal(got[inner], rec[start + shift:][inner])


def test_as_recorded_turns_down_only_what_goes_over(job):
    """A loud recording, and an EQ that boosts its tones over 0 dBFS: each track is turned down just enough."""
    from leadertape.sound.cleanup.clean import EqSpec
    make_recording(job.audio, ((1, 0.0005, 0), (35, 0.7, 220), (3, 0.0005, 0), (20, 0.7, 330), (2, 0.0005, 0)))
    job.output = OutputSpec(formats=["wav"], level="as-recorded")
    job.eq = EqSpec(low_shelf_hz=1000, low_shelf_db=6.0)
    plan = pipeline.analyse(job, offline())
    pipeline.render(plan)
    over = [w for w in plan.result.warnings if "went over 0 dBFS with the EQ" in str(w)]
    assert len(over) == 2
    for it in plan.items:
        assert it.gain < 0
        assert audio.peak_db(it.file) == pytest.approx(audio.AS_RECORDED_MAX_DB, abs=0.05)


def test_templates():
    example = {"artist": "Artist", "title": "Title (Original Mix)", "album": "Album EP", "album_artist": "Artist",
               "label": "Label", "catno": "CAT001", "year": "1996", "genre": "Techno", "position": "A1", "number": "01",
               "total": "4", "date": "2026-12-07"}
    assert set(example) == set(output.EXAMPLE) == set(output.FIELDS)
    v = dict(example, catno="", position="")
    assert output.render("{catno} - {artist} - {title}", v) == ["Artist - Title (Original Mix)"]
    assert output.render("{artist} - {catno} - {title}", v) == ["Artist - Title (Original Mix)"]
    assert output.render("{artist} - {title} [{catno}]", v) == ["Artist - Title (Original Mix)"]
    assert output.render("{position}. {title}", v) == ["Title (Original Mix)"]
    assert output.render("{label}/{catno} {album}", v) == ["Label", "Album EP"]
    assert output.render("{album_artist}/{album} [{catno}]", example) == ["Artist", "Album EP [CAT001]"]
    # Characters a file name can't have, and a field's own slash, don't make folders or escape the output folder.
    assert output.render("{artist}: {title}?", {"artist": "AC/DC", "title": "What"}) == ["AC-DC- What-"]
    assert output.render("../{album}", example) == ["Album EP"]
    assert output.render("/{album}", example) == ["Album EP"]
    assert output.render("{catno}", v) == []
    # A folder per release; with nothing to call it, the day of the recording, never loose among the folders.
    assert output.folders(output.DEFAULT_FOLDER, v) == ["Artist - Album EP"]
    assert output.folders(output.DEFAULT_FOLDER, dict(v, album="")) == ["Artist"]
    assert output.folders(output.DEFAULT_FOLDER, dict(v, album="", album_artist="")) == ["Vinyl Rips 2026-12-07"]
    assert output.folders("{catno}/{position}", v) == ["Vinyl Rips 2026-12-07"]
    with pytest.raises(LeadertapeError, match=r"\{artsit\}"):
        OutputSpec(name="{artsit} - {title}").check()
    with pytest.raises(LeadertapeError, match="subfolders"):
        OutputSpec(name="{artist}/{title}").check()
    assert output.label_and_catno("TEST Label – TEST001, Other – X2") == ("TEST Label", "TEST001")
    assert output.label_and_catno("TEST Label – none") == ("TEST Label", "")
    assert output.label_and_catno("TEST Label – TEST001", "TYPED1") == ("TEST Label", "TYPED1")


def test_names_from_templates_collide_into_numbers(job):
    job.output = OutputSpec(name="{album}", folder="{album_artist}/{album} [{catno}]")
    plan = pipeline.analyse(job, offline())
    files = plan.plan_files()
    folder = job.out_root / "TEST Artist" / "TEST EP"
    assert [f["mp3"] for f in files] == [folder / "TEST EP.mp3", folder / "TEST EP (2).mp3"]
    assert plan.out_dir == folder


def two_releases(job):
    """The rip with a track from each of two releases, both with a track of the same name."""
    job.tracklist_file.write_text("Artist: TEST Artist\nAlbum: TEST EP\n\nA1  Same   0:35\n\n"
                                  "Artist: TEST Artist\nAlbum: TEST LP\n\nB1  Same  0:20\n")
    return job


def test_each_release_gets_its_own_folder(job):
    """Two releases on one recording: a folder each, in the one the files go in, which the report names, with each
    track's folder."""
    plan = pipeline.analyse(two_releases(job), offline())
    ep, lp = job.out_root / "TEST Artist - TEST EP", job.out_root / "TEST Artist - TEST LP"
    assert plan.folders == [ep, lp] and plan.folder == job.out_root and plan.out_dir == ep
    pipeline.render(plan)
    assert [it.file for it in plan.items] == [ep / "TEST Artist - Same.mp3", lp / "TEST Artist - Same.mp3"]
    assert all(it.file.exists() for it in plan.items) and plan.report_file.parent == ep
    text = plan.report_file.read_text()
    assert f"Files are in `{job.out_root}`." in text
    assert "| TEST Artist - TEST EP/TEST Artist - Same.mp3 |" in text
    assert "| TEST Artist - TEST LP/TEST Artist - Same.mp3 |" in text


def test_files_from_before_are_left_as_they_are(job):
    """Made again in another format, a rip's old files aren't deleted, or listed: they're the user's."""
    plan = pipeline.analyse(job, offline())
    first = pipeline.render(plan)
    old = sorted(first.glob("*.mp3"))
    plan.set_output(OutputSpec(formats=["flac"], folder="{album}"))
    pipeline.render(plan)
    assert old and all(p.exists() for p in old)
    assert ".mp3" not in plan.report_file.read_text()


def test_the_cue_sheet_goes_beside_the_recording(job):
    """The cue sheet and the exact splits are named after the recording and go in its folder; the recording isn't
    copied, and nothing of it goes with the files."""
    job.output = OutputSpec(archive=True)
    plan = pipeline.analyse(job, offline())
    before = plan.recording.read_bytes()
    out = pipeline.render(plan)
    assert sorted(p.name for p in out.iterdir()) == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3",
                                                     "TEST Artist - TEST EP - Leadertape report.md"]
    cue_file, splits_file = archive.names(plan.recording)
    assert (cue_file.name, splits_file.name) == ("TEST recording.cue", "TEST recording - splits.json")
    assert cue_file.parent == plan.recording.parent and plan.recording.read_bytes() == before
    assert not list(plan.recording.parent.glob("*.flac"))
    cue = cue_file.read_text()
    assert 'FILE "TEST recording.aif" AIFF' in cue and cue.count("TRACK ") == 2
    seg = plan.items[1].segment
    frames = int((plan.offset + seg.cut_start) * 75)
    assert f'TITLE "Second"\n    PERFORMER "TEST Artist"\n    INDEX 01 {frames // 4500:02d}:{frames // 75 % 60:02d}:{frames % 75:02d}' in cue
    splits = json.loads(splits_file.read_text())
    assert next(iter(splits.items())) == ("format", 1) and [t["track"] for t in splits["tracks"]] == [1, 2]
    assert splits["recording"] == "TEST recording.aif" and splits["checksum"] == plan.checksum and splits["bits"] == 24
    assert splits["tracks"][1]["in"] == pytest.approx(plan.offset + seg.cut_start, abs=1e-6)
    assert splits["tracks"][1]["files"] == ["TEST Artist - Second.mp3"]
    # Made again with a split moved, both are written again.
    plan.move_split(0, plan.offset + plan.items[0].segment.music_end + 0.2)
    plan.releases[plan.items[0].release_id].album = "TEST LP"
    pipeline.render(plan)
    assert 'TITLE "TEST LP"' in cue_file.read_text() and json.loads(splits_file.read_text())["tracks"][0]["album"] == "TEST LP"
    assert archive.written(plan.recording) == [cue_file, splits_file]
    # Splits from before they said their format are Leadertape's too: known, and written over.
    before = {k: v for k, v in json.loads(splits_file.read_text()).items() if k != "format"}
    splits_file.write_text(json.dumps({**before, "leadertape": "1.2.0"}))
    assert archive.written(plan.recording) == [cue_file, splits_file]
    pipeline.render(plan)
    assert json.loads(splits_file.read_text())["format"] == 1


def test_a_cue_sheet_leadertape_didnt_write_is_left_alone(job):
    """One beside the recording already (from another app, or for another recording of the same name) isn't
    written over, and isn't counted as Leadertape's: the report says so, and the files are made."""
    job.output = OutputSpec(archive=True)
    plan = pipeline.analyse(job, offline())
    cue, splits = archive.names(plan.recording)
    cue.write_text('FILE "TEST recording.aif" WAVE\n  TRACK 01 AUDIO\n')
    splits.write_text(json.dumps({"leadertape": "0.1", "recording": "TEST recording.wav"}))
    theirs = cue.read_bytes(), splits.read_bytes()
    pipeline.render(plan)
    assert (cue.read_bytes(), splits.read_bytes()) == theirs and archive.written(plan.recording) == []
    assert [n for n in plan.result.notes if "“TEST recording.cue”" in n and "left as it is" in n]
    assert [n for n in plan.result.notes if "“TEST recording - splits.json”" in n]
    assert all(it.file.exists() for it in plan.items)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_a_recording_where_nothing_can_be_written_still_makes_its_files(job, tmp_path):
    """The report says the cue sheet couldn't be written, and where; the make finishes."""
    locked = tmp_path / "TEST locked"
    locked.mkdir()
    job.audio = Path(shutil.copy(job.audio, locked / job.audio.name))
    job.output = OutputSpec(archive=True)
    plan = pipeline.analyse(job, offline())
    locked.chmod(0o555)
    try:
        pipeline.render(plan)
        assert [p.name for p in locked.iterdir()] == [job.audio.name]
    finally:
        locked.chmod(0o755)
    [warning] = [w for w in plan.result.warnings if "cue sheet couldn't be written" in w]
    assert "TEST locked" in warning and warning in plan.report_file.read_text()
    assert all(it.file.exists() for it in plan.items)


def test_a_plan_from_before_still_makes_mp3s(job):
    """A plan as the first release saved it (version 3), with none of what later ones added, still makes its files."""
    job.output = OutputSpec(folder="Vinyl Rips {date}")
    plan = pipeline.analyse(job, offline())
    d = json.loads((Path(__file__).parent / "fixtures" / "plan-v3.json").read_text())
    assert d["version"] == 3
    d |= {"recording": str(plan.recording), "checksum": plan.checksum, "info": plan.info, "stages": [], "gap": None}
    d["options"] |= {"audio": str(plan.recording), "out_root": str(job.out_root), "clean": None,
                     "output": dataclasses.asdict(job.output)}
    d["report"]["chain"] = []
    for row, it in zip(d["items"], plan.items):
        row["segment"] = dataclasses.asdict(it.segment)
    d["items"][0]["files"] = {"mp3": str(job.out_root / "Vinyl Rips x" / "TEST Artist - First.mp3")}
    old = Plan.from_dict(d)
    assert old.to_dict()["version"] == migrate.PLAN_VERSION
    assert old.options.output == OutputSpec(folder="Vinyl Rips {date}")
    assert old.items[0].files == {"mp3": job.out_root / "Vinyl Rips x" / "TEST Artist - First.mp3"}
    out = pipeline.render(old)
    assert sorted(p.name for p in out.glob("*.mp3")) == ["TEST Artist - First.mp3", "TEST Artist - Second.mp3"]


def test_cli_options():
    parse = lambda *a: cli.output_options(cli.build_parser().parse_args(list(a)), None)
    assert parse() == OutputSpec()
    spec = parse("--format", "AIFF, mp3", "--bits", "16", "--rate", "48000", "--level", "as-recorded",
                 "--name", "{catno} {title}", "--folder-name", "{album}", "--archive", "--mp3", "v0")
    assert spec == OutputSpec(formats=["aiff", "mp3"], bits=16, rate="48000", level="as-recorded", name="{catno} {title}",
                              folder="{album}", archive=True, mp3="v0")
    assert parse("--cdj") == OutputSpec(formats=["aiff"], bits=24, rate="max48")
    with pytest.raises(LeadertapeError, match="--cdj"):
        parse("--cdj", "--format", "wav")
    with pytest.raises(LeadertapeError, match="Unknown format 'ogg'"):
        parse("--format", "ogg")
    with pytest.raises(LeadertapeError, match="--loud sets the level"):
        cli.output_options(cli.build_parser().parse_args(["--level", "as-recorded"]), object())
    assert [output.lossless_rate("max48", r) for r in (44100, 48000, 88200, 96000, 176400, 192000)] == \
        [44100, 48000, 44100, 48000, 44100, 48000]


@pytest.mark.parametrize("whole", [False, True])
def test_the_cli_never_writes_over_the_recording(job, whole):
    from leadertape import inputs
    from leadertape.sound.sound_types import EqSpec

    folder = job.out_root / "TEST Artist - TEST EP"
    folder.mkdir(parents=True)
    job.audio = Path(shutil.copy(job.audio, folder / ("TEST EP.aiff" if whole else "TEST Artist - Second.aiff")))
    before = inputs.sha256(job.audio)
    job.eq = EqSpec(high_shelf_db=-3)
    job.output = OutputSpec(formats=["aiff"], one_file=whole)
    with pytest.raises(LeadertapeError, match=job.audio.name):
        pipeline.run(job, offline())
    assert list(folder.iterdir()) == [job.audio] and inputs.sha256(job.audio) == before


def test_a_cue_sheet_cannot_write_through_a_link_at_its_temporary_name(tmp_path):
    recording = tmp_path / "TEST recording.aif"
    recording.write_bytes(b"TEST audio")
    cue, _ = archive.names(recording)
    link = cue.with_name(f".{cue.name}.tmp")
    link.hardlink_to(recording)
    archive.write_text(cue, "TEST cue")
    assert cue.read_text() == "TEST cue" and link.samefile(recording) and recording.read_bytes() == b"TEST audio"
