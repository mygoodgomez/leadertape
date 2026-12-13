"""Starting the web app: the address other devices use (--lan) and its QR code."""

import secrets
import socket

from .. import paths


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

