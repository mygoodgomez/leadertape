"""Exercise WebKit's media path before a long run. The clip is one second of silence."""

import subprocess
import sys
import tempfile

from playwright.sync_api import Error, sync_playwright


def check():
    # WebKitGTK spools media here even when TMPDIR points elsewhere.
    with tempfile.TemporaryFile(dir="/var/tmp"):
        pass
    clip = subprocess.check_output(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc",
                                    "-t", "1", "-f", "mp3", "pipe:1"])
    with sync_playwright() as pw:
        browser = pw.webkit.launch()
        page = browser.new_page()
        page.route("http://127.0.0.1/check.mp3", lambda r: r.fulfill(body=clip, content_type="audio/mpeg"))
        page.set_content('<audio muted src="http://127.0.0.1/check.mp3"></audio>')
        page.evaluate("() => { document.querySelector('audio').play() }")
        page.wait_for_function("document.querySelector('audio').currentTime > 0.1", timeout=10_000)
        browser.close()


if __name__ == "__main__":
    try:
        check()
    except (OSError, Error, subprocess.CalledProcessError) as e:
        sys.exit(f"WebKit playback failed. Check access to /var/tmp, media codecs and WebKit libraries "
                 f"(docs/checks.md).\n{e}")
    print("WebKit played the silent MP3.")
