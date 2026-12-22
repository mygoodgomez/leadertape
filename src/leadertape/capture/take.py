"""What the server and the recording's own process (`record_worker`) both go by, for a take: apart from either, so the
server has it without what works on the sound."""

from pathlib import Path

STOP_AFTER_S = 60.0         # (s) auto-stop's wait after the music, unless it's given (Settings: 30 s to 5 minutes)
FAKE_NAME = "Test input"    # a fake input's name, unless it's given one


def free_name(folder: Path, name: str) -> Path:
    dest, n = folder / name, 2
    while dest.exists():
        dest = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return dest


def partial(folder: Path, name: str) -> Path:
    """Where a take is written while it's recording: hidden in the folder it's going in."""
    return folder / f".{name}.recording"
