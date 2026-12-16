"""The update feed's new entry (docs/releasing.md, “Updates”), for mac/release.sh once the disk image is notarised:

    /usr/bin/python3 -I mac/appcast.py --dmg dist/Leadertape-0.2.0.dmg --version 0.2.0 --build 200 \\
        --url https://github.com/<repo>/releases/download/v0.2.0/Leadertape-0.2.0.dmg --public-key <SUPublicEDKey> \\
        [--feed appcast.xml] --out dist/appcast.xml [--notes dist/Leadertape-0.2.0-notes.md] [--key-file FILE]

1. What's new: the entry for this version in CHANGELOG.md (`## 0.2.0`, down to the next `## `), refused if there's
   none. Shown in the update window as Markdown.
2. The feed it's added to (`--feed`, the one published; none before the first release) is refused unless its own
   signature is good, checked before any of it is read; then unless every entry's build (`sparkle:version`) is a
   whole number lower than this one: copies take an update only when its build is higher than theirs
   (mac/build-number.sh).
3. The disk image signed for Sparkle (bin/sign_update: its EdDSA signature and length), with the release key in the
   keychain, or in `--key-file` (the tests' throwaway key). The key must be the one the app was built with
   (`--public-key`, its Info.plist's SUPublicEDKey), or every copy would refuse the update.
4. The entry: its title, the date, the build (`sparkle:version`, CFBundleVersion), the version
   (`sparkle:shortVersionString`), the oldest macOS (14.0), what's new, and the disk image's address, length and
   signature. Put first, in a copy of the feed (or a new one, naming the app as SURequireFeedBundleIdentifier asks),
   written to `--out`; the feed given isn't changed.
5. The feed signed as a whole (sign_update embeds the signature at its end: Info.plist's SURequireSignedFeed), and
   both signatures checked.
6. With `--notes`, what's new written there too, as the feed has it: the GitHub release's notes (`gh release create
   --notes-file`, as mac/publish-steps.sh prints it).

Exits 1 saying why, with nothing written, if anything's wrong. Runs on the Command Line Tools' Python (3.9).
"""

from __future__ import annotations

import argparse
import email.utils
import os
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAC = ROOT / "mac"
SPARKLE_NS = "http://www.andymatuschak.org/xml-namespaces/sparkle"
BUNDLE_ID = "app.leadertape"
KEYCHAIN_ACCOUNT = "leadertape"          # generate_keys --account: the name the release key is kept under in the keychain
OLDEST_MACOS = "14.0"                     # mac/build.sh's MACOS: LSMinimumSystemVersion


class Refused(Exception):
    pass


def whats_new(changelog: Path, version: str) -> str:
    """The entry for `version` in CHANGELOG.md, without its heading."""
    if not changelog.is_file():
        raise Refused(f"there's no {changelog.name}, for what's new in {version}.")
    lines = changelog.read_text().splitlines()
    heading = re.compile(rf"^##\s+v?{re.escape(version)}(\s|$)")
    starts = [i for i, line in enumerate(lines) if heading.match(line)]
    if not starts:
        raise Refused(f"{changelog.name} has no entry for {version} (a heading “## {version}”): write what's new first.")
    body = []
    for line in lines[starts[0] + 1:]:
        if line.startswith("## "):
            break
        body.append(line)
    text = "\n".join(body).strip()
    if not text:
        raise Refused(f"{changelog.name}'s entry for {version} is empty: write what's new first.")
    return text


def builds(feed: Path, text: str | None = None) -> list[tuple[str, int]]:
    """Each entry's title and build (sparkle:version, an element or the enclosure's attribute), as
    mac/build-number.sh reads them: of `text`, the feed as read already, or else of the file."""
    try:
        root = ET.fromstring(text) if text is not None else ET.parse(feed).getroot()
    except (ET.ParseError, OSError) as e:
        raise Refused(f"{feed} can't be read as a feed: {e}")
    found = []
    for i, item in enumerate(root.iter("item"), 1):
        title = (item.findtext("title") or "untitled").strip()
        enclosure = item.find("enclosure")
        got = item.findtext(f"{{{SPARKLE_NS}}}version")
        if got is None and enclosure is not None:
            got = enclosure.get(f"{{{SPARKLE_NS}}}version")
        got = (got or "").strip()
        if not got:
            raise Refused(f"{feed}: its entry {i} ({title}) has no build number (sparkle:version)")
        if not got.isdigit():
            raise Refused(f"{feed}: its entry {i} ({title}) has the build \"{got}\", not a whole number")
        found.append((title, int(got)))
    return found


VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def download(feed: Path, text: str, repo: str) -> str:
    """The newest release's disk image, for leadertape.app/download (site/publish-feed.sh puts it in the site's store
    as the feed is published): the address of the entry with the highest build, which is the first as this script
    writes the feed. `text` is the feed as signed_feed read it. Refused unless the address is that version's disk
    image on `repo`'s GitHub releases (mac/github-repo), as release.sh names it."""
    listed = builds(feed, text)
    if not listed:
        raise Refused(f"{feed} has no release in it: there's nothing to download.")
    items = list(ET.fromstring(text).iter("item"))
    newest = max(range(len(items)), key=lambda i: listed[i][1])
    item, title = items[newest], listed[newest][0]
    enclosure = item.find("enclosure")
    version = item.findtext(f"{{{SPARKLE_NS}}}shortVersionString")
    if version is None and enclosure is not None:
        version = enclosure.get(f"{{{SPARKLE_NS}}}shortVersionString")
    version = (version or "").strip()
    if not VERSION.fullmatch(version):
        raise Refused(f"{feed}: its newest entry ({title}) has the version \"{version}\", not MAJOR.MINOR.PATCH")
    url = (enclosure.get("url") if enclosure is not None else None) or ""
    expected = f"https://github.com/{repo}/releases/download/v{version}/Leadertape-{version}.dmg"
    if url != expected:
        raise Refused(f"{feed}: its newest entry ({title}) has its disk image at \"{url}\", not {expected}")
    return url


def sign_update(sparkle: Path, key_file: str | None, *args: str) -> subprocess.CompletedProcess:
    key = ["--ed-key-file", key_file] if key_file else ["--account", KEYCHAIN_ACCOUNT]
    return subprocess.run([str(sparkle / "bin" / "sign_update"), *key, *args], capture_output=True, text=True)


def signed_feed(sparkle: Path, key_file: str | None, feed: Path) -> str:
    """The published feed's text, once its signature is known to be good: nothing of it is read as a feed before.
    Read once, and the very bytes checked (a copy of them, as sign_update reads a file), so it can't change between
    being checked and being read."""
    raw = feed.read_bytes()
    with tempfile.TemporaryDirectory(prefix="appcast-") as folder:
        copy = Path(folder) / feed.name
        copy.write_bytes(raw)
        checked = sign_update(sparkle, key_file, "--verify", str(copy))
    if checked.returncode != 0:
        raise Refused(f"{feed} isn't signed with the key updates are signed with, or was changed after: "
                      f"{(checked.stderr or checked.stdout).strip()}")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as e:
        raise Refused(f"{feed} can't be read as a feed: {e}")


def signing_public_key(sparkle: Path, key_file: str | None) -> str:
    """The public half of the key that will sign: from the file, or from the keychain (generate_keys -p)."""
    if key_file:
        run = subprocess.run([str(MAC / "sparkle.sh"), "public-key", key_file], capture_output=True, text=True)
    else:
        run = subprocess.run([str(sparkle / "bin" / "generate_keys"), "--account", KEYCHAIN_ACCOUNT, "-p"],
                             capture_output=True, text=True)
    if run.returncode != 0 or not run.stdout.strip():
        where = key_file or f"the keychain (account “{KEYCHAIN_ACCOUNT}”)"
        raise Refused(f"there's no key for signing updates in {where}: {(run.stderr or run.stdout).strip()}")
    return run.stdout.strip().splitlines()[-1].strip()


def cdata(text: str) -> str:
    return "<![CDATA[" + text.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def attr(text: str) -> str:
    return (text.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;"))


def entry(version: str, build: int, url: str, signature: str, length: int, notes: str, date: str) -> str:
    return f"""    <item>
      <title>Leadertape {version}</title>
      <pubDate>{date}</pubDate>
      <sparkle:version>{build}</sparkle:version>
      <sparkle:shortVersionString>{version}</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>{OLDEST_MACOS}</sparkle:minimumSystemVersion>
      <description sparkle:format="markdown">{cdata(notes)}</description>
      <enclosure url="{attr(url)}" length="{length}" type="application/x-apple-diskimage" sparkle:edSignature="{attr(signature)}"/>
    </item>
"""


NEW_FEED = f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="{SPARKLE_NS}">
  <channel>
    <title>Leadertape</title>
    <link>https://leadertape.app/appcast.xml</link>
    <description>Leadertape's updates</description>
    <language>en</language>
    <sparkle:bundleIdentifier>{BUNDLE_ID}</sparkle:bundleIdentifier>
  </channel>
</rss>
"""


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--dmg", required=True, type=Path)
    p.add_argument("--version", required=True)
    p.add_argument("--build", required=True, type=int)
    p.add_argument("--url", required=True)
    p.add_argument("--public-key", required=True)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--feed", type=Path)
    p.add_argument("--key-file")
    p.add_argument("--notes", type=Path, help="where to write what's new, for the GitHub release's notes")
    p.add_argument("--changelog", type=Path, default=ROOT / "CHANGELOG.md")
    p.add_argument("--sparkle", type=Path)
    p.add_argument("--date", help="RFC 822, as pubDate has it: now by default")
    a = p.parse_args(argv)
    try:
        sparkle = a.sparkle or Path(subprocess.run([str(MAC / "sparkle.sh")], check=True, capture_output=True,
                                                   text=True).stdout.strip())
        if not a.dmg.is_file():
            raise Refused(f"there's no disk image at {a.dmg}.")
        notes = whats_new(a.changelog, a.version)

        if a.feed is not None:
            if not a.feed.is_file():
                raise Refused(f"there's no feed at {a.feed} (before the first release, give none).")
            text = signed_feed(sparkle, a.key_file, a.feed)
            for title, build in builds(a.feed, text):
                if build >= a.build:
                    newest = max(b for _, b in builds(a.feed, text))
                    raise Refused(f"build {a.build} ({a.version}) isn't higher than {newest}, the newest in {a.feed} "
                                  f"({title}): raise the version in pyproject.toml.")
        else:
            text = NEW_FEED

        public = signing_public_key(sparkle, a.key_file)
        if public != a.public_key:
            raise Refused(f"the key that would sign the update (its public half {public}) isn't the one the app was "
                          f"built with ({a.public_key}): every copy would refuse it.")

        signed = sign_update(sparkle, a.key_file, "-p", str(a.dmg))
        signature = signed.stdout.strip()
        if signed.returncode != 0 or not signature:
            raise Refused(f"sign_update couldn't sign {a.dmg.name}: {(signed.stderr or signed.stdout).strip()}")
        date = a.date or email.utils.format_datetime(email.utils.localtime())
        item = entry(a.version, a.build, a.url, signature, a.dmg.stat().st_size, notes, date)

        # First in the channel: before its first entry, or at its end when it has none.
        text = re.sub(r"<!-- sparkle-signatures:.*?-->\s*$", "", text, flags=re.S).rstrip() + "\n"
        at = text.find("<item>")
        if at < 0:
            at = text.find("</channel>")
        if at < 0:
            raise Refused(f"{a.feed} has no channel.")
        at = text.rfind("\n", 0, at) + 1                 # at the start of its line
        text = text[:at] + item + text[at:]

        a.out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=a.out.parent, prefix=".appcast-", suffix=".xml", delete=False) as f:
            f.write(text)
        part = Path(f.name)
        try:
            listed = builds(part)
            if not listed or listed[0][1] != a.build:
                raise Refused(f"the new entry isn't the feed's first: {listed}")
            done = sign_update(sparkle, a.key_file, str(part))
            if done.returncode != 0:
                raise Refused(f"sign_update couldn't sign the feed: {(done.stderr or done.stdout).strip()}")
            for what, check in (("the feed", sign_update(sparkle, a.key_file, "--verify", str(part))),
                                (a.dmg.name, sign_update(sparkle, a.key_file, "--verify", str(a.dmg), signature))):
                if check.returncode != 0:
                    raise Refused(f"{what}'s signature doesn't check: {(check.stderr or check.stdout).strip()}")
            os.replace(part, a.out)
        finally:
            part.unlink(missing_ok=True)
        if a.notes is not None:
            a.notes.write_text(notes + "\n")
    except Refused as e:
        print(f"mac/appcast.py: {e}", file=sys.stderr)
        return 1
    print(f"{a.out}: Leadertape {a.version} (build {a.build}) first, of {len(builds(a.out))}; "
          f"{a.dmg.name}, {a.dmg.stat().st_size} bytes, signed; the feed signed"
          + (f"; what's new in {a.notes}" if a.notes is not None else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
