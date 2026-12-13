"""Building the web page from web/ into server/static/. Used by the installer (hatch_build.py, which loads
this file on its own, so it imports nothing from leadertape) and by `leadertape serve` in a checkout."""

import shutil
import subprocess
from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"
WEB = Path(__file__).resolve().parents[3] / "web"        # in a checkout; absent once installed as a wheel


def up_to_date(web: Path = WEB, static: Path = STATIC) -> bool:
    built = static / "index.html"
    if not built.exists():
        return False
    sources = [p for p in (web / "src").rglob("*") if p.is_file()]
    sources += [web / n for n in ("index.html", "package.json", "package-lock.json", "vite.config.ts") if (web / n).exists()]
    return all(p.stat().st_mtime <= built.stat().st_mtime for p in sources)


def needs_install(web: Path = WEB) -> bool:
    """Whether node_modules is missing, or older than package-lock.json (a dependency was added or changed
    since the last install). npm writes node_modules/.package-lock.json on every install."""
    installed = web / "node_modules" / ".package-lock.json"
    lock = web / "package-lock.json"
    if not installed.exists():
        return True
    return lock.exists() and lock.stat().st_mtime > installed.stat().st_mtime


def build(web: Path = WEB, static: Path = STATIC, *, log=print) -> str | None:
    """Build the page if its source is here and newer than the built copy. Returns why it couldn't, or None."""
    if not (web / "package.json").exists() or up_to_date(web, static):
        return None
    npm = shutil.which("npm")
    if not npm:
        return "Node.js isn't installed, so the web page can't be built (brew install node)."
    log("Building the web page…")
    if needs_install(web):
        r = subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=web, capture_output=True, text=True)
        if r.returncode:
            return f"npm ci failed:\n{r.stdout[-2000:]}{r.stderr[-2000:]}"
    r = subprocess.run([npm, "run", "build"], cwd=web, capture_output=True, text=True)
    if r.returncode:
        return f"Building the web page failed:\n{r.stdout[-2000:]}{r.stderr[-2000:]}"
    return None
