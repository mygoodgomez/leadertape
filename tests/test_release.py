"""mac/release.sh and mac/install.sh (docs/mac-app-plan.md, C1), as far as they go without a Developer ID: the disk
image signed ad hoc, and Leadertape installed into a folder that isn't Applications.

Each runs in a copy of this checkout as it is (its history, and its changes not committed), in a temporary folder:
building writes the page, dist/ and mac/build, and the real checkout's may be in use (a Leadertape running from its
dist/, the page the other tests serve). The copy has no tags and no origin of this checkout's, so what's been released
is only what a test says. Building takes a minute or two, so these are slow (conftest.py), and Mac only."""

import os
import platform
import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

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


@pytest.mark.timeout(1200)
def test_the_ad_hoc_disk_image_and_a_version_released_before(built, tmp_path):
    checkout = built
    out = tmp_path / "out"
    env = environment(LEADERTAPE_RELEASE_DIR=str(out))
    made = run(checkout / "mac" / "release.sh", env=env, check=False)
    assert made.returncode == 0, said(made)[-3000:]
    assert "NOT FOR HANDING OUT. This disk image is signed ad hoc and not notarised" in made.stdout
    image = out / f"Leadertape-{VERSION}-ad-hoc.dmg"
    assert sorted(p.name for p in out.iterdir()) == [image.name]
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
    finally:
        run("hdiutil", "detach", "-quiet", volume, check=False)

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
    assert sorted(p.name for p in out.iterdir()) == [image.name]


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


def test_a_build_number_not_higher_than_the_last_release_s_is_refused(checkout, tmp_path):
    """Released as a later version (the tag v99.0.0), this one's build number is lower: refused before anything is
    built (issue #136). And with a published feed whose newest entry is higher, the same."""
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
