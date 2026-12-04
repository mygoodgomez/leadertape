"""The three steps that need judgement, each one `claude -p` call with a JSON schema for the answer."""

import json
from pathlib import Path

from . import claude_cli


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or list(props), "additionalProperties": False}


STR = {"type": "string"}
NUM = {"type": "number"}
BOOL = {"type": "boolean"}

TRACKLIST_SCHEMA = _obj({
    "source_app": {"type": "string", "enum": ["apple_music", "discogs", "bandcamp", "other"]},
    "catalog_number": STR,
    "tracks": {"type": "array", "items": _obj({
        "position": STR, "title": STR, "artist": STR, "album": STR, "time": STR, "truncated": BOOL})},
    "problem": STR,
})

RESOLVE_SCHEMA = _obj({
    "found": BOOL,
    "discogs_url": STR,
    "bandcamp_url": STR,
    "artist": STR,
    "album": STR,
    "year": STR,
    "label": STR,
    "style_tags": {"type": "array", "items": STR},
    "artwork_url": STR,
    "source_urls": {"type": "array", "items": STR},
    "tracks": {"type": "array", "items": _obj({
        "number": {"type": "integer"}, "position": STR, "title": STR, "duration_seconds": NUM})},
    "notes": STR,
})

REVIEW_SCHEMA = _obj({
    "releases": {"type": "array", "items": _obj({"release_id": STR, "genre": STR, "year": STR, "note": STR})},
    "splits": {"type": "array", "items": _obj({"split_id": {"type": "integer"}, "time": NUM, "confident": BOOL, "reason": STR})},
    "notes": {"type": "array", "items": STR},
})


def read_tracklist(image: Path, *, model: str) -> dict:
    task = f"The screenshot is ./{image.name}. Return its rows."
    return claude_cli.ask("tracklist", task, TRACKLIST_SCHEMA, model=model, files=[image], tools=["Read"])


def read_tracklist_text(text: str, *, model: str) -> dict:
    task = "The tracklist, as it was pasted:\n\n" + text
    return claude_cli.ask("tracklist_text", task, TRACKLIST_SCHEMA, model=model)


def resolve_release(artist: str, album: str, rows: list[dict], *, model: str) -> dict:
    lines = [f"Artist: {artist}", f"Album (as Apple Music shows it): {album}", "Recorded tracks:"]
    lines += [f"- {r['title']} ({r['time']})" for r in rows]
    return claude_cli.ask("resolve", "\n".join(lines), RESOLVE_SCHEMA, model=model, tools=["WebSearch", "WebFetch"])


def review(findings: dict, *, model: str) -> dict:
    task = "Here are the script's findings. Make the calls described in your instructions.\n\n" + json.dumps(findings, indent=1)
    return claude_cli.ask("review", task, REVIEW_SCHEMA, model=model, tools=["WebSearch", "WebFetch"])
