"""The engine's side of the Mac app: `leadertape serve --app`, started and stopped by the app's shell
(docs/mac-app-plan.md, A2). Without --app, none of this is used.

- **stdout is the shell's**: one JSON object a line, and nothing else. `{"t": "ready", "port": 8766, "version":
  "0.1.0"}` once the server is listening (with `--port 0`, on the free port it was given); `{"t": "notify", "kind":
  "review", "text": "…", "rip": "<id>"}` for each notification, which the shell shows instead of osascript (the test
  notification's kind is `test`, with no rip). Everything for a person goes to stderr, which the shell writes to a
  log: anything else written to stdout, by Leadertape, a library or a child process, goes there too.
- **The token is the shell's**, from LEADERTAPE_TOKEN, so that it can make calls of its own (Stop, a file opened
  from Finder), as the page does.
- **Closing stdin stops it**, as Ctrl-C does, so an app that crashes leaves nothing running. What's being recorded
  is kept, as the recorder keeps it on Ctrl-C.
"""

import importlib.metadata
import json
import os
import sys
import threading
from collections.abc import Callable

TOKEN_VAR = "LEADERTAPE_TOKEN"
SHORTEST_TOKEN = 16             # characters: the shell makes a long random one each launch


class Shell:
    def __init__(self) -> None:
        """Takes stdout for the shell's lines, and sends whatever else would have gone there to stderr."""
        sys.stdout.flush()
        self._out = os.fdopen(os.dup(1), "w", encoding="utf-8")
        os.dup2(2, 1)               # fd 1 is stderr from now on, for this process and every child it starts
        self._lock = threading.Lock()

    def line(self, **fields) -> None:
        """One line to the shell. If the shell has gone (a broken pipe), the line is let go: stdin closing stops
        the engine anyway."""
        with self._lock:
            try:
                self._out.write(json.dumps(fields, ensure_ascii=False) + "\n")
                self._out.flush()
            except (OSError, ValueError):       # (ValueError: written to after closing)
                pass

    def ready(self, port: int) -> None:
        self.line(t="ready", port=port, version=importlib.metadata.version("leadertape"))

    def notify(self, kind: str, text: str, rip: str | None) -> None:
        """A notification, for the shell to show (see notices.Notifier)."""
        self.line(t="notify", kind=kind, text=text, rip=rip)

    def on_stdin_closed(self, stop: Callable[[], None]) -> None:
        """Calls `stop` once stdin is closed (the shell quit or crashed), from a thread of its own. Anything the
        shell writes on stdin is ignored for now."""
        def watch() -> None:
            try:
                while os.read(0, 65536):
                    pass
            except OSError:
                pass
            stop()
        threading.Thread(target=watch, name="shell-stdin", daemon=True).start()


def token() -> str | None:
    """The shell's token, or None if it didn't give one long enough."""
    t = os.environ.get(TOKEN_VAR, "")
    return t if len(t) >= SHORTEST_TOKEN else None


def server_class(ready: Callable[[int], None]):
    """uvicorn's Server, calling `ready(port)` once it's listening: the port asked for, or the one it was given for
    port 0."""
    import uvicorn

    class Server(uvicorn.Server):
        async def startup(self, sockets=None) -> None:
            await super().startup(sockets)
            if self.started:
                ready(self.servers[0].sockets[0].getsockname()[1])
    return Server
