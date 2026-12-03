"""Starting the web app: the address other devices use (--lan), its QR code, and the optional login item
that starts vinylrip when you log in to the Mac."""

import os
import plistlib
import secrets
import socket
import subprocess
import sys
from pathlib import Path

from .. import VinylripError, paths

LABEL = "com.vinylrip.serve"


def lan_address() -> str:
    """This Mac's address on the network it would use to reach the internet. A UDP 'connection' only
    picks the route; nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))      # TEST-NET-1: never routed anywhere
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def lan_key() -> str:
    """The LAN key, kept between runs so a phone stays signed in. Readable by you only."""
    path = paths.lan_key_file()
    if path.exists() and (key := path.read_text().strip()):
        return key
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(18)
    path.touch(mode=0o600)
    path.write_text(key + "\n")
    return key


def qr_text(url: str) -> str:
    """The URL as a QR code drawn with block characters, for the terminal."""
    import io

    import segno
    out = io.StringIO()
    segno.make(url, error="m").terminal(out=out, compact=True, border=2)
    return out.getvalue()


# --- login item -----------------------------------------------------------------------------------

def agent_file() -> Path:
    return paths.launch_agents() / f"{LABEL}.plist"


def agent_plist(args: list[str], log: Path) -> bytes:
    """A launchd agent that runs `vinylrip serve <args> --no-open` at login."""
    exe = Path(sys.argv[0]).resolve() if Path(sys.argv[0]).name == "vinylrip" else None
    program = [str(exe)] if exe else [sys.executable, "-m", "vinylrip"]
    return plistlib.dumps({
        "Label": LABEL,
        "ProgramArguments": [*program, "serve", *args, "--no-open"],
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
        "StandardOutPath": str(log),
        "StandardErrorPath": str(log),
        "EnvironmentVariables": {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/opt/homebrew/bin")},
    })


def install_login_item(args: list[str], log: Path) -> Path:
    path = agent_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(agent_plist(args, log))
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", domain, str(path)], capture_output=True)   # an older copy, if loaded
    r = subprocess.run(["launchctl", "bootstrap", domain, str(path)], capture_output=True, text=True)
    if r.returncode != 0:
        raise VinylripError(f"launchctl couldn't load the login item: {r.stderr.strip() or r.returncode}")
    return path


def remove_login_item() -> bool:
    path = agent_file()
    if not path.exists():
        return False
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(path)], capture_output=True)
    path.unlink()
    return True
