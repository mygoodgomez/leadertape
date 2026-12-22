"""mac/release.sh and mac/install.sh (docs/releasing.md), as far as they go without a Developer ID: the disk
image signed ad hoc, and Leadertape installed into a folder that isn't Applications. And the update feed's entry
(mac/appcast.py), which release.sh adds only for a notarised release: made here from a disk image that's only
bytes, signed with a throwaway key.

Each runs in a copy of this checkout as it is (its history, and its changes not committed), in a temporary folder:
building writes the page, dist/ and mac/build, and the real checkout's may be in use (a Leadertape running from its
dist/, the page the other tests serve). The copy has no tags and no origin of this checkout's, so what's been released
is only what a test says. Building takes a minute or two, so these are slow (conftest.py), and Mac only."""

import hashlib
import os
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from leadertape.rip import art
from conftest import AVIF

ROOT = Path(__file__).resolve().parents[1]
VERSION = next(line.split('"')[1] for line in (ROOT / "pyproject.toml").read_text().splitlines()
               if line.startswith("version = "))

pytestmark = pytest.mark.skipif(
    platform.system() != "Darwin" or platform.machine() != "arm64"
    or not all(shutil.which(t) for t in ("swift", "npm", "hdiutil", "codesign")),
    reason="the Mac app is built on a Mac with Apple silicon, with the Command Line Tools and Node.js")


def run(*args, cwd=None, env=None, check=True) -> subprocess.CompletedProcess:
    return subprocess.run([str(a) for a in args], cwd=cwd, env=env, check=check, capture_output=True, text=True)


@pytest.fixture
def checkout(tmp_path) -> Path:
    """A copy of this checkout as it is, with its history and its own git."""
    copy = tmp_path / "leadertape"
    run("git", "clone", "-q", "--shared", ROOT, copy)
    for tag in run("git", "-C", copy, "tag", "-l").stdout.split():
        run("git", "-C", copy, "tag", "-d", tag)
    run("git", "-C", copy, "remote", "remove", "origin")
    listed = run("git", "-C", ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
    for name in filter(None, listed.split("\0")):
        src, dest = ROOT / name, copy / name
        if src.is_file() or src.is_symlink():
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.unlink(missing_ok=True)
            shutil.copy2(src, dest, follow_symlinks=False)
    for name in filter(None, run("git", "-C", ROOT, "ls-files", "-z", "--deleted").stdout.split("\0")):
        (copy / name).unlink(missing_ok=True)
    return copy


@pytest.fixture
def built(checkout) -> Path:
    """The copy, to build in: with this checkout's mac/.cache (Python, ffmpeg), as an APFS clone, when it has one."""
    if (ROOT / "mac" / ".cache").is_dir():
        run("cp", "-cR", ROOT / "mac" / ".cache", checkout / "mac" / ".cache")
    return checkout


def environment(**more) -> dict:
    """Without the identity and the notarisation profile of whoever runs the tests."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("LEADERTAPE_SIGN_IDENTITY", "LEADERTAPE_NOTARY_PROFILE", "LEADERTAPE_INSTALL_DIR")}
    return {**env, **more}


def said(proc) -> str:
    return proc.stdout + proc.stderr


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Where each source archive's hash is pinned: mac/build-ffmpeg.sh for ffmpeg's (FFMPEG_SHA=…), mac/release.sh for the
# Python packages' (SOURCE: name, address, sha256).
PINS = (ROOT / "mac" / "build-ffmpeg.sh").read_text() + (ROOT / "mac" / "release.sh").read_text()
SOURCES = ["dav1d", "ffmpeg", "lame", "mutagen", "soxr"]          # nothing of GCC's (issue #22)


def pinned(path: Path) -> bool:
    """Its hash is the one pinned for it: build-ffmpeg.sh's FFMPEG_SHA=…, or release.sh's SOURCE line for its name."""
    sha = sha256(path)
    return f"_SHA={sha}" in PINS or re.search(rf"^(SOURCE=\")?{re.escape(path.name)} \S+ {sha}\"?$", PINS, re.M) is not None


@pytest.mark.timeout(1200)
def test_the_ad_hoc_disk_image_and_a_version_released_before(built, tmp_path):
    checkout = built
    out = tmp_path / "out"
    env = environment(LEADERTAPE_RELEASE_DIR=str(out))
    made = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert made.returncode == 0, said(made)[-3000:]
    assert "NOT FOR HANDING OUT. This disk image is signed ad hoc and not notarised" in made.stdout
    assert "== No entry in the update feed: this disk image isn't for handing out" in made.stdout
    image = out / f"Leadertape-{VERSION}-ad-hoc.dmg"
    # Beside it, the source of what's bundled under the GPL and the LGPL (issue #15), each archive the one pinned; no
    # appcast.xml.
    sources = sorted(p for p in out.iterdir() if p != image)
    assert [p.name.split("-")[0] for p in sources] == SOURCES, sorted(p.name for p in out.iterdir())
    for p in sources:
        assert pinned(p), f"{p.name} isn't the archive pinned"
        assert f"\n{p}\n" in made.stdout                    # named at the end, with the disk image
    assert "== The source of what's bundled" in made.stdout and "== The source, beside it" in made.stdout
    assert not run("git", "-C", checkout, "tag", "-l").stdout, "an image that isn't released is tagged"

    # Compressed, so read-only by itself: mounted without asking for read-only, nothing can be written to it.
    info = plistlib.loads(run("hdiutil", "imageinfo", "-plist", image).stdout.encode())
    assert info["Format"] == "ULMO"
    run("codesign", "--verify", "--strict", image)
    volume = tmp_path / "volume"
    volume.mkdir()
    run("hdiutil", "attach", "-quiet", "-nobrowse", "-noautoopen", "-mountpoint", volume, image)
    try:
        with pytest.raises(OSError):
            (volume / "written").write_text("")
        assert sorted(p.name for p in volume.iterdir() if not p.name.startswith(".")) == ["Applications",
                                                                                          "Leadertape.app"]
        assert os.readlink(volume / "Applications") == "/Applications"
        assert (volume / ".DS_Store").is_file()          # the window's layout
        app = volume / "Leadertape.app"
        run("codesign", "--verify", "--deep", "--strict", app)
        assert "Signature=adhoc" in run("codesign", "-d", "-vv", app).stderr
        plist = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        assert plist["CFBundleShortVersionString"] == VERSION
        # Its licences say where that source is: the release's own page.
        repo = (checkout / "mac" / "github-repo").read_text().strip()
        readme = (app / "Contents" / "Resources" / "licences" / "README.txt").read_text()
        assert f"as files of its GitHub release:\nhttps://github.com/{repo}/releases/tag/v{VERSION}\n" in readme
        assert "GCC 13.4.0" not in readme
        # Without GCC's runtime libraries, or scipy.odr, the only part of scipy that links them (issue #22).
        scipy = app / "Contents" / "Resources" / "python" / "lib" / "python3.13" / "site-packages" / "scipy"
        assert (scipy / "signal").is_dir() and not (scipy / ".dylibs").exists() and not (scipy / "odr").exists()
        # Without mac/check.sh's hooks (issue vinylrip#181): not marked, and none of their names in the shell.
        assert "LeadertapeCheckHooks" not in plist
        plain = run(checkout / "mac" / "check-hooks.sh", app, check=False)
        assert (plain.returncode, plain.stdout) == (1, f"{app}: without mac/check.sh's hooks\n")
        assert "Without mac/check.sh's hooks (mac/check-hooks.sh)" in made.stdout
        # On the image too, ffmpeg and ffprobe have all they load, and start (issue #154).
        resources = app / "Contents" / "Resources"
        libraries = sorted(p.name for p in (resources / "lib").iterdir())
        assert {n.split(".")[0] for n in libraries} == {"libavcodec", "libavdevice", "libavfilter", "libavformat",
                                                        "libavutil", "libswresample", "libswscale"}
        found = run(checkout / "mac" / "check-ffmpeg.sh", app).stdout.splitlines()
        assert found[0] == ("ffmpeg and ffprobe start, and load macOS's own libraries and 7 of the app's own: "
                            f"{' '.join(libraries)}")
        assert found[1].startswith("ffmpeg has all the engine's source asks for: ")
    finally:
        run("hdiutil", "detach", "-quiet", volume, check=False)

    # An app with them is refused: marked so, or with their names in its shell.
    built_app = checkout / "dist" / "Leadertape.app"
    for how in ("marked", "names"):
        copy = tmp_path / how / "Leadertape.app"
        run("ditto", built_app, copy)
        if how == "marked":
            run("/usr/libexec/PlistBuddy", "-c", "Add :LeadertapeCheckHooks bool true", copy / "Contents" / "Info.plist")
        else:
            with open(copy / "Contents" / "MacOS" / "Leadertape", "ab") as f:
                f.write(b"\0LEADERTAPE_SHELL_INFO\0")
        found = run(checkout / "mac" / "check-hooks.sh", copy, check=False)
        assert found.returncode == 0 and found.stdout.startswith(f"{copy}: built with mac/check.sh's hooks ("), found.stdout
        assert ("Info.plist's LeadertapeCheckHooks" if how == "marked" else "LEADERTAPE_SHELL_INFO in its binary") \
            in found.stdout

    # Its Python is compiled only, but for Leadertape's own source, and every module the engine imports loads (issue
    # #153). One that's missing is found, though Leadertape imports it only inside a function.
    python = Path("Contents", "Resources", "python", "lib", "python3.13")
    shipped = {p.relative_to(built_app / python).parts[:2] for p in (built_app / python).rglob("*.py")}
    assert shipped == {("site-packages", "leadertape")}
    copy = tmp_path / "missing" / "Leadertape.app"
    run("ditto", built_app, copy)
    check = checkout / "mac" / "check-modules.sh"
    assert "a traceback shows Leadertape's lines" in run(check, copy).stdout
    (copy / python / "site-packages" / "uvicorn" / "config.pyc").unlink()
    missing = run(check, copy, check=False)
    assert missing.returncode == 1
    assert "ModuleNotFoundError: No module named 'uvicorn.config' (uvicorn doesn't load: leadertape/cli.py, " in missing.stderr

    # What's wrong with ffmpeg's libraries is found (issue #154): one of them missing, there twice, or loaded from
    # elsewhere on this Mac.
    check = checkout / "mac" / "check-ffmpeg.sh"
    avutil = next(n for n in libraries if n.startswith("libavutil."))
    for how, says in (("missing", f"loads {avutil}, which isn't in "),
                      ("twice", f"libavutil.dylib is named @loader_path/../lib/{avutil}, not by where it is in lib/."),
                      ("unused", "libavutil.dylib is loaded by nothing: a copy too many."),
                      ("linked", "libavutil.dylib isn't a library: lib/ holds each of ffmpeg's once, and nothing else."),
                      ("elsewhere", f"loads /opt/homebrew/lib/{avutil}, which isn't macOS's own or in lib/.")):
        copy = tmp_path / f"ffmpeg-{how}"
        for folder in ("bin", "lib"):
            run("ditto", built_app / "Contents" / "Resources" / folder, copy / folder)
        library = copy / "lib" / avutil
        if how == "missing":
            library.unlink()
        elif how in ("twice", "unused"):
            shutil.copy(library, copy / "lib" / "libavutil.dylib")
            if how == "unused":
                run("install_name_tool", "-id", "@loader_path/../lib/libavutil.dylib", copy / "lib" / "libavutil.dylib")
        elif how == "linked":
            (copy / "lib" / "libavutil.dylib").symlink_to(avutil)
        else:
            run("install_name_tool", "-change", f"@loader_path/../lib/{avutil}", f"/opt/homebrew/lib/{avutil}",
                copy / "bin" / "ffprobe")
        found = run(check, copy, check=False)
        assert found.returncode == 1 and not found.stdout and says in found.stderr, (how, said(found))

    # And what the engine comes to ask for that this ffmpeg hasn't, or that can't be read out of its source, is found.
    copy = tmp_path / "asks" / "Leadertape.app"
    run("ditto", built_app, copy)
    preview = copy / python / "site-packages" / "leadertape" / "rip" / "preview.py"
    source = preview.read_text()
    line = 1 + source[:source.index('"-c:a", "pcm_s16le"')].count("\n")
    for asked, says in (('"-c:a", "libopus"', f"this ffmpeg has no encoder libopus, which the engine asks for: "
                                              f"leadertape/rip/preview.py, line {line}\n"),
                        ('"-c:a", os.environ["CODEC"]', f"leadertape/rip/preview.py, line {line}: what -c:a is given can't be "
                                                        "read from the source (os.environ['CODEC'])")):
        preview.write_text(source.replace('"-c:a", "pcm_s16le"', asked, 1))
        found = run(check, copy, check=False)
        assert found.returncode == 1 and says in found.stderr, said(found)

    # Every kind of recording and of cover the tests open opens with the app's own ffmpeg, which is built without what
    # Leadertape never asks for: those tests again, with it first on PATH. AVIF, which they make with an encoder it
    # hasn't got (so theirs is skipped), from one made before.
    path = f"{built_app / 'Contents' / 'Resources' / 'bin'}:{os.environ['PATH']}"
    own = {**{k: v for k, v in env.items() if not k.startswith("PYTEST_")}, "PATH": path}
    opened = run(sys.executable, "-m", "pytest", "-q", "-rs", "-n", "2", "-p", "no:cacheprovider",
                 "tests/test_covers.py", "tests/test_output.py", "tests/sound/test_audio.py",
                 "tests/test_plan.py::test_other_recording_formats", cwd=ROOT, env=own, check=False)
    assert opened.returncode == 0, said(opened)[-3000:]
    assert re.findall(r"^SKIPPED .*: (.*)$", opened.stdout, re.M) == ["AVIF is made with ffmpeg's SVT-AV1"], opened.stdout
    (tmp_path / "TEST photo.avif").write_bytes(AVIF)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PATH", path)
        cover = art.as_cover(tmp_path / "TEST photo.avif", tmp_path / "TEST cover")
        assert (cover.suffix, art.image_size(cover)) == (".jpg", (16, 16))

    # Nothing in it names the folder it was built in: of Python's programs, only Python is there.
    assert sorted(p.name for p in (built_app / python).parents[1].joinpath("bin").iterdir()) == ["python", "python3", "python3.13"]
    assert run("grep", "-rlF", checkout, built_app, check=False).stdout == ""

    # Released before: the tag here, then only on origin. Refused before anything is built or made.
    run("git", "-C", checkout, "tag", "-a", f"v{VERSION}", "-m", f"Leadertape {VERSION}")
    again = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert again.returncode == 1
    assert f"Refused: Leadertape {VERSION} was released before (the tag v{VERSION} is here)." in again.stderr
    assert "== The page" not in again.stdout
    origin = tmp_path / "origin.git"
    run("git", "init", "-q", "--bare", origin)
    run("git", "-C", checkout, "remote", "add", "origin", origin)
    run("git", "-C", checkout, "push", "-q", "origin", f"v{VERSION}")
    run("git", "-C", checkout, "tag", "-d", f"v{VERSION}")
    again = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert again.returncode == 1
    assert f"Refused: Leadertape {VERSION} was released before (origin has the tag v{VERSION})." in again.stderr
    assert "== The page" not in again.stdout
    assert sorted(out.iterdir()) == sorted([image, *sources])


@pytest.mark.timeout(1200)
def test_installing_into_a_folder_of_the_tests_own(built, tmp_path):
    checkout = built
    apps = tmp_path / "Applications"
    apps.mkdir()
    env = environment(LEADERTAPE_INSTALL_DIR=str(apps))

    # Without an identity, refused, before anything is built.
    refused = run(checkout / "mac" / "install.sh", env=env, check=False)
    assert refused.returncode == 1
    assert refused.stderr.startswith("\nRefused: LEADERTAPE_SIGN_IDENTITY is unset. Signed ad hoc, each build is a new "
                                     "app to macOS, which then asks for the\nmicrophone again.")
    assert not list(apps.iterdir()) and not (checkout / "dist").exists()
    # An identity that isn't in the keychain, likewise.
    refused = run(checkout / "mac" / "install.sh",
                  env={**env, "LEADERTAPE_SIGN_IDENTITY": "Developer ID Application: Nobody (ABCDE12345)"}, check=False)
    assert refused.returncode == 1
    assert "Refused: no signing identity “Developer ID Application: Nobody (ABCDE12345)” in the keychain." in refused.stderr

    # Told --ad-hoc, it's built and replaces the one there.
    (apps / "Leadertape.app" / "Contents").mkdir(parents=True)
    (apps / "Leadertape.app" / "Contents" / "old").write_text("")
    done = run(checkout / "mac" / "install.sh", "--ad-hoc", env=env, check=False)
    assert done.returncode == 0, said(done)[-3000:]
    assert f"Installed {apps}/Leadertape.app, signed AD HOC: macOS will ask for the microphone again" in done.stdout
    assert sorted(p.name for p in apps.iterdir()) == ["Leadertape.app"]
    assert not (apps / "Leadertape.app" / "Contents" / "old").exists()
    run("codesign", "--verify", "--deep", "--strict", apps / "Leadertape.app")


def test_a_notarisation_profile_without_an_identity_is_refused(checkout, tmp_path):
    env = environment(LEADERTAPE_RELEASE_DIR=str(tmp_path / "out"), LEADERTAPE_NOTARY_PROFILE="leadertape")
    refused = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert refused.returncode == 1
    assert ("Refused: LEADERTAPE_NOTARY_PROFILE is set but LEADERTAPE_SIGN_IDENTITY isn't: Apple notarises only "
            "what's signed with a Developer ID.") in refused.stderr
    assert not (tmp_path / "out").exists() and not (checkout / "dist").exists()


def test_source_that_isn_t_what_s_pinned_is_refused_before_the_build(checkout, tmp_path):
    """The source archives that go beside the disk image (issue #15): the Python packages' must be for the versions the
    lock installs, and each archive must be the one pinned. Refused before anything is built, and nothing fetched."""
    env = environment(LEADERTAPE_RELEASE_DIR=str(tmp_path / "out"))
    lock = checkout / "mac" / "requirements.lock"
    locked = lock.read_text()
    lock.write_text(locked.replace("\nmutagen==1.48.1 ", "\nmutagen==1.49.0 "))
    refused = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert refused.returncode == 1
    assert ("Refused: mac/requirements.lock installs mutagen 1.49.0, but release.sh pins the source for\n"
            "mutagen 1.48.1: move FOR and SOURCE in mac/release.sh to what 1.49.0 needs.") in refused.stderr
    lock.write_text(locked)

    # mutagen's archive, not the one pinned: refused, and taken out of the cache so the next run fetches it afresh.
    src = checkout / "mac" / ".cache" / "src"
    src.mkdir(parents=True)
    (src / "mutagen-1.48.1.tar.gz").write_bytes(b"not mutagen")
    refused = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert refused.returncode == 1
    assert (f"Refused: mutagen-1.48.1.tar.gz: checksum {hashlib.sha256(b'not mutagen').hexdigest()}, not "
            "8f95637ab9f6f305cec6bd1294e197debe207998e3e068596563c74f86b0a173 (SOURCE in mac/release.sh).") \
        in refused.stderr
    assert not (src / "mutagen-1.48.1.tar.gz").exists()
    assert not (tmp_path / "out").exists() and not (checkout / "dist").exists()

    # ffmpeg's, likewise (mac/build-ffmpeg.sh sources, which release.sh runs): ffmpeg's own archive is checked first.
    ffmpeg = next(line.split()[0].split("=")[1] for line in PINS.splitlines() if line.startswith("FFMPEG="))
    (src / f"ffmpeg-{ffmpeg}.tar.xz").write_bytes(b"not ffmpeg")
    refused = run(checkout / "mac" / "build-ffmpeg.sh", "sources", check=False)
    assert refused.returncode == 1 and not refused.stdout
    assert refused.stderr.startswith(f"ffmpeg-{ffmpeg}.tar.xz: checksum {hashlib.sha256(b'not ffmpeg').hexdigest()}, not ")
    assert not (src / f"ffmpeg-{ffmpeg}.tar.xz").exists()
    assert not list((checkout / "mac" / ".cache").glob("ffmpeg-*"))          # nothing built


def test_a_build_number_not_higher_than_the_last_release_s_is_refused(checkout, tmp_path):
    """Released as a later version (the tag v99.0.0), this one's build number is lower: refused before anything is
    built (issue vinylrip#136). And with a published feed whose newest entry is higher, the same."""
    env = environment(LEADERTAPE_RELEASE_DIR=str(tmp_path / "out"))
    run("git", "-C", checkout, "tag", "v99.0.0")
    refused = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert refused.returncode == 1
    assert "isn't higher than 990000" in refused.stderr
    assert not (checkout / "dist").exists()

    run("git", "-C", checkout, "tag", "-d", "v99.0.0")
    feed = tmp_path / "appcast.xml"
    feed.write_text('<?xml version="1.0"?><rss xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">'
                    "<channel><item><title>Leadertape 99.0.0</title><sparkle:version>990000</sparkle:version></item>"
                    "</channel></rss>")
    refused = run(checkout / "mac" / "release.sh", env={**env, "LEADERTAPE_APPCAST": str(feed)}, check=False)
    assert refused.returncode == 1
    assert "isn't higher than 990000, the newest in" in refused.stderr
    assert not (checkout / "dist").exists()


# --- The update feed's entry (mac/appcast.py)

SPARKLE_NS = "http://www.andymatuschak.org/xml-namespaces/sparkle"
APPCAST = ROOT / "mac" / "appcast.py"
CHANGELOG = """# What's new in Leadertape

## 0.3.0

Faster.

## 0.2.0

- Records & plays.
- A second line, with <b>no HTML</b> and ]]> in it.

## 0.1.0

First release.
"""


@pytest.fixture(scope="module")
def sparkle() -> Path:
    """Sparkle's tools (mac/sparkle.sh fetches them, pinned, into mac/.cache)."""
    return Path(run(ROOT / "mac" / "sparkle.sh").stdout.strip())


@pytest.fixture
def key(tmp_path) -> tuple[Path, str]:
    """A throwaway key, as a file, and its public half."""
    file = tmp_path / "key"
    file.write_text(run("sh", "-c", "head -c 32 /dev/urandom | base64").stdout)
    return file, run(ROOT / "mac" / "sparkle.sh", "public-key", file).stdout.strip()


def appcast(tmp_path, key, version, build, out, feed=None, public=None, changelog=CHANGELOG, dmg=None, notes=None):
    if dmg is None:
        dmg = tmp_path / f"Leadertape-{version}.dmg"
        dmg.write_bytes(os.urandom(4096 + build))
    (tmp_path / "CHANGELOG.md").write_text(changelog)
    return run("/usr/bin/python3", "-I", APPCAST, "--dmg", dmg, "--version", version, "--build", build,
               "--url", f"https://github.com/someone/leadertape/releases/download/v{version}/{dmg.name}",
               "--public-key", public or key[1], "--out", out, "--key-file", key[0],
               "--changelog", tmp_path / "CHANGELOG.md", "--date", "Mon, 14 Dec 2026 10:00:00 +0000",
               *(["--feed", feed] if feed else []), *(["--notes", notes] if notes else []), check=False)


def sp(name: str) -> str:
    return f"{{{SPARKLE_NS}}}{name}"


def verified(sparkle, key, *args) -> bool:
    return run(sparkle / "bin" / "sign_update", "--verify", "--ed-key-file", key[0], *args, check=False).returncode == 0


def test_the_feed_s_entry_from_the_changelog(sparkle, key, tmp_path):
    out = tmp_path / "out" / "appcast.xml"
    notes = tmp_path / "out" / "Leadertape-0.2.0-notes.md"
    made = appcast(tmp_path, key, "0.2.0", 200, out, notes=notes)
    assert made.returncode == 0, said(made)
    # What's new, for the GitHub release's notes too (issue #29): the same as the feed's.
    assert notes.read_text() == "- Records & plays.\n- A second line, with <b>no HTML</b> and ]]> in it.\n"
    assert made.stdout.rstrip().endswith(f"; what's new in {notes}")
    root = ET.parse(out).getroot()
    channel = root.find("channel")
    assert channel.findtext(sp("bundleIdentifier")) == "app.leadertape"     # SURequireFeedBundleIdentifier
    (item,) = channel.findall("item")
    assert item.findtext("title") == "Leadertape 0.2.0"
    assert item.findtext("pubDate") == "Mon, 14 Dec 2026 10:00:00 +0000"
    assert item.findtext(sp("version")) == "200"                     # CFBundleVersion, which Sparkle compares
    assert item.findtext(sp("shortVersionString")) == "0.2.0"
    assert item.findtext(sp("minimumSystemVersion")) == "14.0"
    description = item.find("description")
    assert description.get(sp("format")) == "markdown"
    assert description.text == "- Records & plays.\n- A second line, with <b>no HTML</b> and ]]> in it."
    dmg = tmp_path / "Leadertape-0.2.0.dmg"
    enclosure = item.find("enclosure")
    assert enclosure.get("url") == "https://github.com/someone/leadertape/releases/download/v0.2.0/Leadertape-0.2.0.dmg"
    assert enclosure.get("length") == str(dmg.stat().st_size)
    assert enclosure.get("type") == "application/x-apple-diskimage"
    assert verified(sparkle, key, dmg, enclosure.get(sp("edSignature")))
    assert verified(sparkle, key, out)                               # the feed itself (SURequireSignedFeed)
    assert "<!-- sparkle-signatures:" in out.read_text()
    # What mac/build-number.sh reads of it, as release.sh's LEADERTAPE_APPCAST: 200, the newest. (Refused or not, as
    # this checkout's own version is below 0.2.0 or above it.)
    checked = run(ROOT / "mac" / "build-number.sh", "check", out, check=False)
    assert f"than 200, the newest in {out}" in checked.stdout + checked.stderr

    # The next release's entry: first, in a copy of the feed published, which is left as it was; the one before kept.
    published = out.read_text()
    newer = tmp_path / "out" / "appcast-0.3.0.xml"
    made = appcast(tmp_path, key, "0.3.0", 300, newer, feed=out)
    assert made.returncode == 0, said(made)
    assert out.read_text() == published
    items = ET.parse(newer).getroot().find("channel").findall("item")
    assert [(i.findtext("title"), i.findtext(sp("version"))) for i in items] == [("Leadertape 0.3.0", "300"),
                                                                                 ("Leadertape 0.2.0", "200")]
    assert items[0].find("description").text == "Faster."
    assert verified(sparkle, key, newer)
    assert newer.read_text().count("<!-- sparkle-signatures:") == 1


def test_a_build_not_higher_than_the_feed_s_newest_is_refused(sparkle, key, tmp_path):
    feed = tmp_path / "appcast.xml"
    assert appcast(tmp_path, key, "0.2.0", 200, feed).returncode == 0
    for build in (200, 199, 100):
        out = tmp_path / f"appcast-{build}.xml"
        refused = appcast(tmp_path, key, "0.2.0", build, out, feed=feed)
        assert refused.returncode == 1
        assert refused.stderr == (f"mac/appcast.py: build {build} (0.2.0) isn't higher than 200, the newest in {feed} "
                                  "(Leadertape 0.2.0): raise the version in pyproject.toml.\n")
        assert not out.exists()


def test_what_the_feed_s_entry_refuses(sparkle, key, tmp_path):
    out = tmp_path / "appcast.xml"
    # No entry in CHANGELOG.md for this version.
    refused = appcast(tmp_path, key, "0.4.0", 400, out)
    assert refused.returncode == 1 and not out.exists()
    assert "CHANGELOG.md has no entry for 0.4.0 (a heading “## 0.4.0”): write what's new first." in refused.stderr
    # A key that isn't the one the app was built with: every copy would refuse the update.
    other = run(ROOT / "mac" / "sparkle.sh", "public-key", ROOT / "mac" / ".cache" / "sparkle-test-key").stdout.strip() \
        if (ROOT / "mac" / ".cache" / "sparkle-test-key").exists() else "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
    refused = appcast(tmp_path, key, "0.2.0", 200, out, public=other)
    assert refused.returncode == 1 and not out.exists()
    assert f"isn't the one the app was built with ({other}): every copy would refuse it." in refused.stderr
    # A published feed changed since it was signed (or signed with another key).
    assert appcast(tmp_path, key, "0.2.0", 200, out).returncode == 0
    out.write_text(out.read_text().replace("Records &amp; plays", "Records &amp; plays!").replace(
        "Records & plays", "Records & plays!"))
    refused = appcast(tmp_path, key, "0.3.0", 300, tmp_path / "next.xml", feed=out)
    assert refused.returncode == 1 and not (tmp_path / "next.xml").exists()
    assert f"{out} isn't signed with the key updates are signed with, or was changed after" in refused.stderr
    # Nothing of a feed is read before its signature is known to be good: one that isn't XML at all is refused for
    # its signature, not for what it holds.
    for garbage in (b"not a feed at all", b"<rss><channel><item><title>x</title></item>", b"\xff\xfe\x00"):
        out.write_bytes(garbage)
        refused = appcast(tmp_path, key, "0.3.0", 300, tmp_path / "next.xml", feed=out)
        assert refused.returncode == 1 and not (tmp_path / "next.xml").exists()
        assert f"{out} isn't signed with the key updates are signed with, or was changed after" in refused.stderr
        assert "can't be read as a feed" not in refused.stderr


# --- The home page's download (site/publish-feed.sh): the newest disk image in the feed (mac/appcast.py's download)

def download(feed: Path, repo: str = "someone/leadertape") -> subprocess.CompletedProcess:
    """What publish-feed.sh reads of a feed for https://leadertape.app/download, as it reads it: on the Command Line
    Tools' Python, with mac/ on its path, once the feed's signature is good (that part is signed_feed's, above)."""
    return run("/usr/bin/python3", "-I", "-c", """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import appcast
feed = Path(sys.argv[2])
try:
    print(appcast.download(feed, feed.read_text(), sys.argv[3]))
except appcast.Refused as e:
    sys.exit(str(e))
""", ROOT / "mac", feed, repo, check=False)


def disk_image(version: str, repo: str = "someone/leadertape") -> str:
    return f"https://github.com/{repo}/releases/download/v{version}/Leadertape-{version}.dmg"


def test_the_download_is_the_feed_s_newest_disk_image(sparkle, key, tmp_path):
    first, second = tmp_path / "appcast.xml", tmp_path / "appcast-0.3.0.xml"
    assert appcast(tmp_path, key, "0.2.0", 200, first).returncode == 0
    assert appcast(tmp_path, key, "0.3.0", 300, second, feed=first).returncode == 0
    for feed, version in ((first, "0.2.0"), (second, "0.3.0")):
        got = download(feed)
        assert got.returncode == 0, said(got)
        assert got.stdout == disk_image(version) + "\n"
    # The newest is the highest build, wherever it is in the feed.
    text = second.read_text()
    items = re.findall(r"    <item>.*?</item>\n", text, re.S)
    assert len(items) == 2
    swapped = tmp_path / "swapped.xml"
    swapped.write_text(text.replace(items[0] + items[1], items[1] + items[0]))
    assert download(swapped).stdout == disk_image("0.3.0") + "\n"
    # Only on the repo's own releases: this one's, as mac/github-repo names it.
    refused = download(second, "mygoodgomez/leadertape")
    assert refused.returncode == 1
    assert refused.stderr == (f"{second}: its newest entry (Leadertape 0.3.0) has its disk image at "
                              f"\"{disk_image('0.3.0')}\", not {disk_image('0.3.0', 'mygoodgomez/leadertape')}\n")


def feed_of(tmp_path, *entries: tuple[str, int, str]) -> Path:
    """A feed by hand (not signed: download reads only what signed_feed has checked), its entries (version, build,
    the disk image's address)."""
    items = "".join(f"""    <item>
      <title>Leadertape {version}</title>
      <sparkle:version>{build}</sparkle:version>
      <sparkle:shortVersionString>{version}</sparkle:shortVersionString>
      <enclosure url="{url}" length="1" type="application/x-apple-diskimage" sparkle:edSignature="x"/>
    </item>
""" for version, build, url in entries)
    feed = tmp_path / "feed.xml"
    feed.write_text(f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="{SPARKLE_NS}">
  <channel>
    <title>Leadertape</title>
{items}  </channel>
</rss>
""")
    return feed


def test_what_the_download_refuses(tmp_path):
    feed = feed_of(tmp_path)
    refused = download(feed)
    assert refused.returncode == 1 and refused.stdout == ""
    assert refused.stderr == f"{feed} has no release in it: there's nothing to download.\n"
    for version, url in (
        ("0.3.0", disk_image("0.2.0")),                                       # another version's
        ("0.3.0", disk_image("0.3.0", "someone/else")),                       # another repo's
        ("0.3.0", disk_image("0.3.0").replace("https:", "http:")),
        ("0.3.0", disk_image("0.3.0") + "?x"),
        ("0.3.0", disk_image("0.3.0").replace(".dmg", "-ad-hoc.dmg")),        # an image that isn't for handing out
        ("0.3.0", ""),
    ):
        feed = feed_of(tmp_path, (version, 300, url), ("0.2.0", 200, disk_image("0.2.0")))
        refused = download(feed)
        assert refused.returncode == 1 and refused.stdout == "", url
        assert refused.stderr == (f"{feed}: its newest entry (Leadertape {version}) has its disk image at \"{url}\", "
                                  f"not {disk_image(version)}\n")
    for version in ("0.3", "0.3.0b1", "v0.3.0", "0.3.0/../../x", ""):
        feed = feed_of(tmp_path, (version, 300, disk_image(version)))
        refused = download(feed)
        assert refused.returncode == 1 and refused.stdout == "", version
        title = f"Leadertape {version}".strip()
        assert refused.stderr == f"{feed}: its newest entry ({title}) has the version \"{version}\", not MAJOR.MINOR.PATCH\n"


def test_a_release_without_nik_s_keys_or_what_s_new_is_refused_before_anything(checkout, tmp_path):
    """Not with a real Developer ID: the names are only named, and refused before the keychain is asked anything.
    Refused without the key for updates, without Leadertape's Discogs key (issue vinylrip#83), and without what's new."""
    discogs_app = tmp_path / "discogs-app.json"
    env = environment(LEADERTAPE_RELEASE_DIR=str(tmp_path / "out"),
                      LEADERTAPE_SIGN_IDENTITY="Developer ID Application: Nobody (ABCDE12345)",
                      LEADERTAPE_NOTARY_PROFILE="nobody", LEADERTAPE_DISCOGS_APP=str(discogs_app))
    (checkout / "mac" / "sparkle-public-key.txt").write_text("# none yet\n")
    refused = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert refused.returncode == 1
    assert "Refused: there's no key for updates in mac/sparkle-public-key.txt yet" in refused.stderr
    (checkout / "mac" / "sparkle-public-key.txt").write_text("# The real key\nVLiijaB0gFA06MKyJD/0yCRQ5k5sIw1a7Brv6tJRhM0=\n")
    refused = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert refused.returncode == 1
    assert "Refused: there's no Discogs key in" in refused.stderr
    discogs_app.write_text('{"key": "TEST-key", "secret": "TEST-secret"}')
    (checkout / "CHANGELOG.md").write_text("# What's new\n\n## 0.0.1\n\nOlder.\n")
    refused = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert refused.returncode == 1
    assert f"Refused: CHANGELOG.md has no entry for {VERSION} (a heading “## {VERSION}”)" in refused.stderr
    assert not (tmp_path / "out").exists() and not (checkout / "dist").exists()


def test_the_steps_that_publish_a_release_can_be_pasted_as_they_are(tmp_path):
    """mac/publish-steps.sh, the end of release.sh (issue #29): three commands, each a line a shell runs as it is, with
    every file named in full, whatever is in its path: the tag pushed, the GitHub release, the feed."""
    where = tmp_path / "it's a \"release\" $HOME"
    dmg, notes, feed = where / "Leadertape-0.5.0.dmg", where / "Leadertape-0.5.0-notes.md", where / "appcast.xml"
    archives = [where / "mutagen-1.48.1.tar.gz", where / "soxr 0.1.3.tar.xz"]
    printed = run(ROOT / "mac" / "publish-steps.sh", "0.5.0", "someone/leadertape", dmg, notes, feed, *archives).stdout
    lines = printed.splitlines()
    assert lines[0] == "Nothing is published yet. Each of these lines can be pasted as it is, in this order:"
    commands = lines[2:5]
    assert [shlex.split(c) for c in commands] == [
        ["git", "-C", str(ROOT), "push", "origin", "v0.5.0"],
        ["gh", "release", "create", "v0.5.0", str(dmg), *map(str, archives), "--repo", "someone/leadertape",
         "--title", "Leadertape 0.5.0", "--notes-file", str(notes)],
        [str(ROOT / "site" / "publish-feed.sh"), str(feed)],
    ]
    # And as the shells read them, bash and the Mac's own zsh: each word as it's meant, nothing left open.
    for shell in ("/bin/bash", "/bin/zsh"):
        for c in commands:
            words = run(shell, "-c", f"set -- {c.split(' ', 1)[1]}; printf '%s\\n' \"$@\"").stdout.splitlines()
            assert words == shlex.split(c)[1:], (shell, c)
    assert "https://github.com/someone/leadertape/releases/download/v0.5.0/Leadertape-0.5.0.dmg" in printed
    assert "<" not in printed and "Not as a pre-release" in printed
