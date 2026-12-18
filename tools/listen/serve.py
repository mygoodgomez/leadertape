"""The listening page: plays a rendered session's clips (clips.py) in sync, and keeps the verdicts.

    python tools/listen/serve.py CLIPS_FOLDER [--port 8765] [--open]
    python tools/listen/serve.py CLIPS_FOLDER --summary        # the verdicts so far, as text

It listens on 127.0.0.1 only. Each verdict is added to verdicts.json in the clips folder as it's given.

In a blind session the variants other than the original are shuffled for each clip and shown as A, B, C…; the
shuffle is kept here, in blind.json in the clips folder, and the page is never told it. Clips are served by
window and slot, not by file name. A verdict in verdicts.json carries the mapping, and the results view shows it
for the clips that have been answered.
"""

import argparse
import json
import random
import string
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE = HERE / "page.html"
MANIFEST = "clips.json"


class Listening:
    """A rendered session: its slots, the blind shuffle, and the verdicts."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.manifest = json.loads((folder / MANIFEST).read_text())
        self.blind = bool(self.manifest.get("blind"))
        self.lock = threading.Lock()
        self.windows = {w["id"]: w for w in self.manifest["windows"]}
        self.shuffle = self._shuffle()

    # --- slots -------------------------------------------------------------------------------------------

    def _shuffle(self) -> dict[str, list[str]]:
        """For each window, the order its compared variants are shown in (A, B, C… in a blind session): kept in
        blind.json, so it stays the same when the server starts again."""
        path = self.folder / "blind.json"
        kept = json.loads(path.read_text()) if path.exists() else {}
        rng = random.SystemRandom()
        changed = False
        for wid, w in self.windows.items():
            names = [t["name"] for t in w["tracks"] if t["role"] == "variant" and t["name"] != "original"]
            if sorted(kept.get(wid, [])) != sorted(names):
                order = names[:]
                if self.blind:
                    rng.shuffle(order)
                kept[wid] = order
                changed = True
        if changed:
            path.write_text(json.dumps(kept, indent=2) + "\n")
        return kept

    def slots(self, wid: str) -> list[dict]:
        """What the page can switch between, in order: the original, the compared variants, and what each took
        out. Each has the label the page shows ("A", or the name when not blind) and the variant it is."""
        w = self.windows[wid]
        by_name = {t["name"]: t for t in w["tracks"] if t["role"] == "variant"}
        removed = {t["of"]: t for t in w["tracks"] if t["role"] == "removed"}
        order = self.shuffle[wid]
        label = {n: (string.ascii_uppercase[i] if self.blind else n) for i, n in enumerate(order)}
        out = []
        if "original" in by_name:
            out.append({"label": "original", "variant": "original", "file": by_name["original"]["file"],
                        "compared": len(order) < 2})
        out += [{"label": label[n], "variant": n, "file": by_name[n]["file"], "compared": True} for n in order]
        out += [{"label": f"{label[n]} removed", "variant": f"{n} removed", "file": removed[n]["file"],
                 "compared": False} for n in order if n in removed]
        return out

    def mapping(self, wid: str) -> dict[str, str]:
        return {s["label"]: s["variant"] for s in self.slots(wid)}

    # --- what the page is told ---------------------------------------------------------------------------

    def session(self) -> dict:
        answered = self.latest()
        return {
            "title": self.manifest.get("title", ""), "blind": self.blind,
            "windows": [{
                "id": wid, "label": w.get("label", ""), "note": w.get("note", ""),
                "recording": Path(w["recording"]).name, "start": w["start"], "end": w["end"],
                "sample_rate": w.get("sample_rate"),
                "slots": [{"label": s["label"], "compared": s["compared"]} for s in self.slots(wid)],
                "verdict": ({k: answered[wid].get(k) for k in ("choice", "ranking", "note")} if wid in answered else None),
            } for wid, w in self.windows.items()],
        }

    def clip(self, wid: str, slot: int) -> Path:
        return self.folder / self.slots(wid)[slot]["file"]

    # --- verdicts ------------------------------------------------------------------------------------------

    def verdicts(self) -> list[dict]:
        path = self.folder / "verdicts.json"
        return json.loads(path.read_text() or "[]") if path.exists() else []

    def latest(self) -> dict[str, dict]:
        """Each window's last verdict."""
        return {v["window"]: v for v in self.verdicts() if v.get("window") in self.windows}

    def add_verdict(self, body: dict) -> dict:
        wid = str(body.get("window", ""))
        if wid not in self.windows:
            raise ValueError(f"no window {wid!r}")
        mapping = self.mapping(wid)
        compared = [s["label"] for s in self.slots(wid) if s["compared"]]
        choice, ranking = body.get("choice"), body.get("ranking")
        if ranking is not None:
            if sorted(ranking) != sorted(compared):
                raise ValueError(f"a ranking puts every one of {compared} in order")
            choice = ranking[0]
        elif choice == "same":
            ranking = None
        elif choice in compared and len(compared) == 2:
            ranking = [choice, next(c for c in compared if c != choice)]
        elif choice is not None:
            raise ValueError(f"the choice is one of {compared}, or \"same\"")
        w = self.windows[wid]
        entry = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "window": wid, "label": w.get("label", ""),
            "recording": w["recording"], "start": w["start"], "end": w["end"], "blind": self.blind,
            "choice": choice, "ranking": ranking,
            "winner": None if choice in (None, "same") else mapping[choice],
            "ranking_names": [mapping[r] for r in ranking] if ranking else None,
            "note": str(body.get("note") or ""), "mapping": mapping,
            "compared": [mapping[c] for c in compared],
        }
        with self.lock:
            all_ = self.verdicts()
            all_.append(entry)
            path = self.folder / "verdicts.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(all_, indent=2) + "\n")
            tmp.replace(path)
        return entry

    def results(self) -> dict:
        """The answered windows with what each slot was, and a tally by variant."""
        latest = self.latest()
        rows, tally = [], {}
        for wid, w in self.windows.items():
            v = latest.get(wid)
            if not v or v["choice"] is None:          # not answered (a note alone reveals nothing)
                continue
            rows.append({"id": wid, "label": w.get("label", ""), "choice": v["choice"], "winner": v["winner"],
                         "ranking": v["ranking_names"], "note": v["note"], "mapping": v["mapping"]})
            names = v["compared"]
            for n in names:
                tally.setdefault(n, {"first": 0, "same": 0, "ranks": []})
            if v["choice"] == "same":
                for n in names:
                    tally[n]["same"] += 1
            elif v["ranking_names"]:
                tally[v["ranking_names"][0]]["first"] += 1
                for i, n in enumerate(v["ranking_names"], 1):
                    tally[n]["ranks"].append(i)
        summary = [{"variant": n, "first": t["first"], "same": t["same"],
                    "mean_rank": round(sum(t["ranks"]) / len(t["ranks"]), 2) if t["ranks"] else None}
                   for n, t in sorted(tally.items(), key=lambda kv: -kv[1]["first"])]
        return {"answered": len(rows), "of": len(self.windows), "windows": rows, "variants": summary}


def summary_text(results: dict) -> str:
    lines = [f"{results['answered']} of {results['of']} clips answered."]
    for s in results["variants"]:
        rank = f", mean rank {s['mean_rank']}" if s["mean_rank"] is not None else ""
        lines.append(f"  {s['variant']}: better in {s['first']}, can't tell in {s['same']}{rank}")
    for r in results["windows"]:
        said = "can't tell" if r["choice"] == "same" else " > ".join(r["ranking"] or [])
        lines.append(f"{r['id']} {r['label']}: {said}" + (f" ({r['note']})" if r["note"] else ""))
    return "\n".join(lines)


def handler(listening: Listening):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, body: bytes, kind: str):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def json(self, data, status=HTTPStatus.OK):
            self.send(status, json.dumps(data).encode(), "application/json")

        def do_GET(self):
            parts = self.path.split("?")[0].strip("/").split("/")
            if parts == [""]:
                return self.send(HTTPStatus.OK, PAGE.read_bytes(), "text/html; charset=utf-8")
            if parts == ["api", "session"]:
                return self.json(listening.session())
            if parts == ["api", "results"]:
                return self.json(listening.results())
            if len(parts) == 4 and parts[:2] == ["api", "clip"] and parts[2] in listening.windows and parts[3].isdigit():
                slots = listening.slots(parts[2])
                if int(parts[3]) < len(slots):
                    return self.send(HTTPStatus.OK, listening.clip(parts[2], int(parts[3])).read_bytes(), "audio/wav")
            self.json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self):
            if self.path != "/api/verdict":
                return self.json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                entry = listening.add_verdict(body)
            except (ValueError, json.JSONDecodeError) as e:
                return self.json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            self.json({"ok": True, "choice": entry["choice"], "ranking": entry["ranking"]})

    return Handler


def make_server(folder: Path, port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(("127.0.0.1", port), handler(Listening(folder)))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("folder", type=Path, help="the clips folder clips.py rendered")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    p.add_argument("--summary", action="store_true", help="print the verdicts so far, and stop")
    a = p.parse_args(argv)
    folder = a.folder.expanduser().resolve()
    if not (folder / MANIFEST).exists():
        print(f"error: no {MANIFEST} in {folder}: render the session first (clips.py)", file=sys.stderr)
        return 1
    if a.summary:
        print(summary_text(Listening(folder).results()))
        return 0
    server = make_server(folder, a.port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Listening page: {url}  (verdicts go to {folder / 'verdicts.json'}; Ctrl-C stops it)", flush=True)
    if a.open:
        subprocess.run(["open", url])
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
