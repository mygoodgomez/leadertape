"""The page's TypeScript types (web/src/api.gen.ts) match the server's schemas."""

from leadertape.server import openapi


def test_page_types_are_current():
    assert openapi.TARGET.read_text() == openapi.text(), (
        "web/src/api.gen.ts is out of date: run `python -m leadertape.server.openapi`")


def test_every_json_route_has_a_response_schema():
    """A route without one would leave the page guessing its shape."""
    from leadertape.server.app import create_app
    import tempfile
    from pathlib import Path
    binary = {"/api/jobs/{job_id}/art/{n}", "/api/jobs/{job_id}/events", "/api/record/events",
              "/api/jobs/{job_id}/files/{name}/peaks", "/api/jobs/{job_id}/files/{name}/levels",
              "/api/jobs/{job_id}/made/{index}/levels", "/api/search/cover",
              "/api/jobs/{job_id}/files/{name}", "/api/jobs/{job_id}/made/{index}", "/api/jobs/{job_id}/report", "/api/jobs/{job_id}/peaks", "/api/jobs/{job_id}/audio", "/"}
    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(Path(tmp) / "i", Path(tmp) / "o", home=Path(tmp) / "h", notify=False, token="-")
        app.state.jobs.stop()
        missing = [r.path for r in app.routes if getattr(r, "response_model", "n/a") is None and r.path not in binary]
    assert not missing, missing


def test_types_from_schemas():
    assert openapi.ts({"anyOf": [{"type": "string"}, {"type": "null"}]}) == "string | null"
    assert openapi.ts({"type": "array", "items": {"enum": ["a", "b"]}}) == '("a" | "b")[]'
    assert openapi.ts({"type": "object", "additionalProperties": {"type": "integer"}}) == "Record<string, number>"
    assert openapi.ts({"$ref": "#/components/schemas/Job"}) == "Job"


def test_stream_events_match_their_schema():
    """Progress events reach the page over the stream, which FastAPI doesn't check, so check here."""
    import dataclasses
    from leadertape import events
    from leadertape.server import schemas
    assert {f.name for f in dataclasses.fields(events.Event)} == set(schemas.ProgressEvent.model_fields)
    schemas.ProgressEvent.model_validate(dataclasses.asdict(events.Event("step", "Reading", step="checksum")))
