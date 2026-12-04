"""Where vinylrip keeps things, all in one place. Each location is read when it's asked for, so an
environment variable can move it (the tests move every one of them into a temporary folder).

| What                      | Where                                          | Override           |
|---------------------------|------------------------------------------------|--------------------|
| rips, settings, LAN key   | <checkout>/data, or ~/Music/vinylrip/data when installed             | VINYLRIP_HOME   |
| analysis and lookup cache | <checkout>/data/cache, or ~/Music/vinylrip/data/cache when installed | VINYLRIP_CACHE  |
| Discogs token             | <checkout>/.env, or ~/Music/vinylrip/.env when installed             | VINYLRIP_ENV    |
| recordings to process     | <checkout>/to-process, or ~/Music/vinylrip/to-process when installed | --folder        |
| MP3s                      | <checkout>/output, or ~/Music/vinylrip/output when installed         | --out           |

data/, .env, to-process/ and output/ are git-ignored.
"""

import os
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[2]


def _env(name: str, default: Path) -> Path:
    return Path(os.environ[name]).expanduser() if os.environ.get(name) else default


def home() -> Path:
    return _env("VINYLRIP_HOME", _work() / "data")


def jobs() -> Path:
    return home() / "jobs"


def settings_file() -> Path:
    return home() / "settings.json"


def lan_key_file() -> Path:
    return home() / "lan_key"


def cache() -> Path:
    return _env("VINYLRIP_CACHE", _work() / "data" / "cache")


def env_file() -> Path:
    """Secrets, as NAME=value lines: DISCOGS_TOKEN."""
    return _env("VINYLRIP_ENV", _work() / ".env")


def in_checkout() -> bool:
    """Running from a clone of the repo (an editable install), rather than an installed copy."""
    return (CHECKOUT / "pyproject.toml").exists()


def _work() -> Path:
    return CHECKOUT if in_checkout() else Path.home() / "Music" / "vinylrip"


def inbox() -> Path:
    """The default to-process folder."""
    return _work() / "to-process"


def output() -> Path:
    """The default folder that 'Vinyl Rips <date>' folders go in."""
    return _work() / "output"
