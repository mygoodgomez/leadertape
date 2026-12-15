"""The Mac app's build number (mac/build-number.sh, issue vinylrip#136): made from the version alone, so it only ever rises
and is the same in any copy of the source (a shallow clone, history rewritten); and the check mac/release.sh runs,
which refuses a build that isn't higher than every one already in the feed."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "mac" / "build-number.sh"
SPARKLE = 'xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle"'


def checkout(where: Path, version: str) -> Path:
    """A copy of what the script reads: mac/build-number.sh, and pyproject.toml with this version."""
    (where / "mac").mkdir(parents=True)
    shutil.copy(SCRIPT, where / "mac" / "build-number.sh")
    (where / "pyproject.toml").write_text(f'[project]\nname = "leadertape"\nversion = "{version}"\n')
    return where


def run(where: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(where / "mac" / "build-number.sh"), *args], capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C"})


def number(where: Path) -> int:
    r = run(where)
    assert r.returncode == 0, r.stderr
    return int(r.stdout)


def feed(path: Path, *items: str) -> Path:
    path.write_text(f'<?xml version="1.0" encoding="utf-8"?>\n<rss version="2.0" {SPARKLE}>\n<channel>'
                    f'<title>Leadertape</title>{"".join(items)}</channel>\n</rss>\n')
    return path


def entry(version: str, build: str, *, attribute: bool = False) -> str:
    """A feed entry as Sparkle 2's generate_appcast writes it, or with the build on its enclosure, as older feeds do."""
    if attribute:
        return (f'<item><title>{version}</title><enclosure url="https://example.com/{version}.dmg" '
                f'sparkle:version="{build}" sparkle:shortVersionString="{version}" length="1"/></item>')
    return (f'<item><title>{version}</title><sparkle:version>{build}</sparkle:version>'
            f'<sparkle:shortVersionString>{version}</sparkle:shortVersionString>'
            f'<enclosure url="https://example.com/{version}.dmg" sparkle:edSignature="x" length="1"/></item>')


def test_this_checkout_has_one():
    r = subprocess.run([str(SCRIPT)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert int(r.stdout) > 0


@pytest.mark.parametrize("version, build", [("0.1.0", 100), ("0.1.1", 101), ("0.2.0", 200), ("0.10.3", 1003),
                                            ("1.0.0", 10000), ("2.99.99", 29999), ("12.0.1", 120001)])
def test_made_from_the_version(tmp_path, version, build):
    assert number(checkout(tmp_path, version)) == build


def test_it_rises_with_the_version(tmp_path):
    versions = ["0.0.1", "0.1.0", "0.1.1", "0.1.9", "0.1.10", "0.1.99", "0.2.0", "0.9.0", "0.10.0", "0.99.99",
                "1.0.0", "1.0.1", "1.1.0", "2.0.0", "10.0.0"]
    builds = [number(checkout(tmp_path / v, v)) for v in versions]
    assert builds == sorted(set(builds))


@pytest.mark.parametrize("version", ["0.1", "0.1.0.1", "0.100.0", "0.1.100", "01.0.0", "0.01.0", "0.1.0b1",
                                     "0.1.0.dev0", "1.0.0-rc1", "", "v0.1.0"])
def test_refuses_a_version_it_cant_make_one_from(tmp_path, version):
    r = run(checkout(tmp_path, version))
    assert r.returncode == 1 and r.stdout == ""
    assert f'the version in pyproject.toml is "{version}"' in r.stderr


def git(where: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "T",
           "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com"}
    return subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A repo of 12 commits at version 0.3.1, as Leadertape's is with its history."""
    where = checkout(tmp_path / "repo", "0.3.1")
    git(where, "init", "-q", "-b", "main")
    for i in range(12):
        (where / "notes.txt").write_text(f"{i}\n")
        git(where, "add", "-A")
        git(where, "commit", "-q", "-m", f"commit {i}")
    return where


def test_the_same_in_a_shallow_clone(repo, tmp_path):
    """GitHub Actions fetches one commit by default: the number was 1 there, and is 301 everywhere now."""
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", "--depth", "1", repo.as_uri(), str(clone)], check=True, capture_output=True)
    assert git(clone, "rev-list", "--count", "HEAD") == "1" != git(repo, "rev-list", "--count", "HEAD")
    assert number(repo) == number(clone) == 301


def test_the_same_once_history_is_rewritten(repo):
    """Issue vinylrip#86 rewrites history, and the public repo may start with none: here, every commit squashed into one."""
    before = number(repo)
    root = git(repo, "rev-list", "--max-parents=0", "HEAD")
    git(repo, "reset", "-q", "--soft", root)
    git(repo, "commit", "-q", "--amend", "-m", "Leadertape, history started afresh")
    assert git(repo, "rev-list", "--count", "HEAD") == "1"
    assert number(repo) == before == 301


def test_the_same_on_a_branch_with_more_commits(repo):
    git(repo, "switch", "-q", "-c", "long-branch")
    for i in range(30):
        git(repo, "commit", "-q", "--allow-empty", "-m", f"more {i}")
    assert number(repo) == 301


def test_the_same_with_no_git_at_all(repo):
    shutil.rmtree(repo / ".git")
    assert number(repo) == 301


def test_build_sh_takes_it_from_the_script_not_git():
    build = (ROOT / "mac" / "build.sh").read_text()
    assert "rev-list" not in build
    assert 'BUILD=$("$MAC/build-number.sh")' in build and 's/@BUILD@/$BUILD/' in build


# The check mac/release.sh runs before it builds a release.

@pytest.mark.parametrize("last, ok", [("0", True), ("99", True), ("200", True), ("0200", True), ("201", False),
                                      ("202", False), ("10000", False)])
def test_check_against_the_last_number(tmp_path, last, ok):
    r = run(checkout(tmp_path, "0.2.1"), "check", last)
    if ok:
        assert r.returncode == 0, r.stderr
        assert r.stdout == f"Build 201 (0.2.1) is higher than {int(last)}, the newest released.\n"
    else:
        assert r.returncode == 1 and r.stdout == ""
        assert r.stderr == (f"mac/build-number.sh: build 201 (0.2.1) isn't higher than {int(last)}, the newest "
                            "released: raise the version in pyproject.toml\n")


@pytest.mark.parametrize("attribute", [False, True])
def test_check_against_the_feed(tmp_path, attribute):
    path = feed(tmp_path / "appcast.xml", entry("0.1.0", "100", attribute=attribute),
                entry("0.3.0", "300", attribute=not attribute), entry("0.2.0", "200", attribute=attribute))
    higher = run(checkout(tmp_path / "next", "0.3.1"), "check", str(path))
    assert higher.returncode == 0, higher.stderr
    assert higher.stdout == f"Build 301 (0.3.1) is higher than 300, the newest in {path}.\n"
    for version in ["0.3.0", "0.2.5", "0.0.1"]:               # the newest again, or one between, or older
        r = run(checkout(tmp_path / version, version), "check", str(path))
        assert r.returncode == 1 and r.stdout == ""
        assert f"isn't higher than 300, the newest in {path}: raise the version in pyproject.toml" in r.stderr


def test_check_against_a_feed_with_no_entries(tmp_path):
    path = feed(tmp_path / "appcast.xml")
    r = run(checkout(tmp_path / "c", "0.1.0"), "check", str(path))
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"Build 100 (0.1.0) is higher than 0, as {path} has no entries yet.\n"


def test_check_refuses_a_feed_it_cant_trust(tmp_path):
    c = checkout(tmp_path / "c", "9.0.0")
    cases = {
        "missing.xml": "there's no feed at {} (before the first release, give 0 instead)",
        "broken.xml": "{} can't be read as a feed",
        "no-build.xml": "{}: its entry 2 (0.2.0) has no build number (sparkle:version)",
        "dotted.xml": '{}: its entry 1 (0.1.0) has the build "0.1.0", not a whole number',
    }
    (tmp_path / "broken.xml").write_text("<rss><channel><item>")
    feed(tmp_path / "no-build.xml", entry("0.1.0", "100"), "<item><title>0.2.0</title><enclosure url='x'/></item>")
    feed(tmp_path / "dotted.xml", entry("0.1.0", "0.1.0"))
    for name, words in cases.items():
        r = run(c, "check", str(tmp_path / name))
        assert r.returncode == 1 and r.stdout == "", name
        assert r.stderr == f"mac/build-number.sh: {words.format(tmp_path / name)}\n"


def test_check_ignores_a_version_attribute_that_isnt_sparkles(tmp_path):
    """<rss version="2.0"> and the XML declaration's version aren't builds."""
    path = feed(tmp_path / "appcast.xml", entry("0.1.0", "100"))
    r = run(checkout(tmp_path / "c", "0.1.1"), "check", str(path))
    assert r.returncode == 0 and "higher than 100," in r.stdout


@pytest.mark.parametrize("args", [["check"], ["check", "1", "2"], ["publish"], ["100"]])
def test_usage(tmp_path, args):
    r = run(checkout(tmp_path, "0.1.0"), *args)
    assert r.returncode == 1 and r.stderr.startswith("mac/build-number.sh: usage: mac/build-number.sh")
