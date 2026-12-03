"""Where vinylrip keeps things, all in one place. Each location is read when it's asked for, so an
environment variable can move it (the tests move every one of them into a temporary folder).

| What                      | Where                                          | Override           |
|---------------------------|------------------------------------------------|--------------------|
| rips, settings, LAN key   | ~/Library/Application Support/vinylrip         | VINYLRIP_HOME      |
| analysis and lookup cache | ~/Library/Caches/vinylrip                      | VINYLRIP_CACHE     |
| Discogs token             | ~/.config/vinylrip/discogs_token               | VINYLRIP_CONFIG    |
| login item                | ~/Library/LaunchAgents                         | VINYLRIP_AGENTS    |
| recordings to process     | <checkout>/to-process, or ~/Music/vinylrip/to-process when installed | --folder |
| MP3s                      | <checkout>/output, or ~/Music/vinylrip/output when installed         | --out    |
"""

import os
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[2]


def _env(name: str, default: Path) -> Path:
    return Path(os.environ[name]).expanduser() if os.environ.get(name) else default


def home() -> Path:
    return _env("VINYLRIP_HOME", Path.home() / "Library" / "Application Support" / "vinylrip")


def jobs() -> Path:
    return home() / "jobs"


def settings_file() -> Path:
    return home() / "settings.json"


def lan_key_file() -> Path:
    return home() / "lan_key"


def serve_log() -> Path:
    return home() / "serve.log"


def cache() -> Path:
    return _env("VINYLRIP_CACHE", Path.home() / "Library" / "Caches" / "vinylrip")


def config() -> Path:
    return _env("VINYLRIP_CONFIG", Path.home() / ".config" / "vinylrip")


def discogs_token_file() -> Path:
    return config() / "discogs_token"


def launch_agents() -> Path:
    return _env("VINYLRIP_AGENTS", Path.home() / "Library" / "LaunchAgents")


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
