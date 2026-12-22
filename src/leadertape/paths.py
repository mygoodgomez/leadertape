"""Where Leadertape keeps things, all in one place. Each location is read when it's asked for, so an
environment variable can move it (the tests move every one of them into a temporary folder).

Run from a checkout (a clone of the repo), everything is kept in the repo, git-ignored. Installed, Leadertape's
own things go where a Mac keeps an app's: its rips and settings in Application Support, and what can be made
again in Caches (which macOS may empty; everything in it is made again when it's asked for).

| What                      | In a checkout          | Installed                                      | Override           |
|---------------------------|------------------------|------------------------------------------------|--------------------|
| rips, settings           | <checkout>/data        | ~/Library/Application Support/Leadertape       | LEADERTAPE_HOME    |
| Discogs token             | <checkout>/.env        | ~/Library/Application Support/Leadertape/.env  | LEADERTAPE_ENV     |
| analysis and lookup cache | <checkout>/data/cache  | ~/Library/Caches/Leadertape                    | LEADERTAPE_CACHE   |
| listening slices          | the cache's previews/<rip id>/, wherever the cache is                    | (the cache's)      |
| recordings                | <checkout>/recordings  | ~/Music/Leadertape/Raw Recordings              | Settings, --folder |
| the files made            | <checkout>/output      | ~/Music/Leadertape/Processed Rips              | Settings, --out    |

The last two are the person's, theirs to choose: see folders.py. Until they were, recordings were kept in a
to-process folder, where the rips from then still read theirs (`to_process`).

data/, .env, recordings/, to-process/ and output/ are git-ignored. Nothing is moved from where an installed copy
kept its own things before (~/Music/vinylrip/data and ~/Music/vinylrip/.env, under the app's old name): there was no such copy to move.
"""

import os
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[2]


def _env(name: str, default: Path) -> Path:
    return Path(os.environ[name]).expanduser() if os.environ.get(name) else default


def home() -> Path:
    return _env("LEADERTAPE_HOME", CHECKOUT / "data" if in_checkout() else _support())


def jobs() -> Path:
    return home() / "jobs"


def settings_file() -> Path:
    return home() / "settings.json"


def cache() -> Path:
    return _env("LEADERTAPE_CACHE", CHECKOUT / "data" / "cache" if in_checkout() else _library() / "Caches" / "Leadertape")


def previews() -> Path:
    """The listening slices, a folder per rip (see server.previews.PreviewCache)."""
    return cache() / "previews"


def cache_folder(checksum: str) -> Path:
    """The folder in the cache of the recording with this checksum."""
    return cache() / checksum[:16]


def analysis_files(cache: Path, start: float) -> tuple[Path, Path]:
    """A recording's analysis copy from `start`, and its waveform's peaks, in its `cache` folder (see
    `recording_cache.analysis_copy`)."""
    return cache / f"analysis-{start:.3f}.npy", cache / f"peaks-{start:.3f}.npy"


def env_file() -> Path:
    """Secrets, as NAME=value lines: DISCOGS_TOKEN."""
    return _env("LEADERTAPE_ENV", CHECKOUT / ".env" if in_checkout() else _support() / ".env")


def in_checkout() -> bool:
    """Running from a clone of the repo (an editable install), rather than an installed copy."""
    return (CHECKOUT / "pyproject.toml").exists()


def _library() -> Path:
    return Path.home() / "Library"


def _support() -> Path:
    return _library() / "Application Support" / "Leadertape"


def _work() -> Path:
    """Where the recordings and the files made are kept by default."""
    return CHECKOUT if in_checkout() else Path.home() / "Music" / "Leadertape"


def recordings() -> Path:
    """Where recordings go, unless another folder is chosen."""
    return _work() / ("recordings" if in_checkout() else "Raw Recordings")


def files() -> Path:
    """Where the rips' folders of made files go, unless another folder is chosen."""
    return _work() / ("output" if in_checkout() else "Processed Rips")


def to_process() -> Path:
    """Where recordings were kept before the Recordings folder: rips from then still read theirs there, and
    nothing else goes in it or is looked for there (but a take left unfinished: see Recorder)."""
    return _work() / "to-process"
