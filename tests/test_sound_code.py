"""The code that works on the sound (numpy, scipy and what's built on them: sound_code.py) is loaded when there's sound
to work on, not before: reading a rip, converting one from an older version, making the page's types and starting the
server do without it. Each of these runs in a Python of its own, as this one has it all loaded."""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from leadertape.capture import rig
from leadertape.rip import as_json, plan
from leadertape.sound import sound_types, speed, track_edges, wow
from leadertape.sound.cleanup import clean, clicks

FIXTURES = Path(__file__).parent / "fixtures"

# Said last by each script: what of numpy, scipy and Leadertape's own code for the sound was loaded.
LOADED = """
def loaded():
    import sys
    return sorted({m.split(".")[0] for m in sys.modules} & {"numpy", "scipy"}) + \\
        sorted(m for m in ("leadertape.sound.cleanup.clean", "leadertape.rip.sound_code") if m in sys.modules)
"""


def run(tmp_path, script: str, *args) -> str:
    """What `script` prints, run in a Python of its own, with every place of Leadertape's in `tmp_path`."""
    done = subprocess.run([sys.executable, "-c", LOADED + script, *map(str, args)], capture_output=True, text=True,
                          timeout=120, env={**os.environ, "LEADERTAPE_HOME": str(tmp_path / "home"),
                                            "LEADERTAPE_CACHE": str(tmp_path / "cache")})
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.parametrize("module", ["leadertape.sound.sound_types", "leadertape.rip.plan", "leadertape.rip.migrate",
                                    "leadertape.server.schemas", "leadertape.server.app", "leadertape.cli"])
def test_a_module_that_needs_no_sound_loads_none(tmp_path, module):
    assert run(tmp_path, f"import {module}\nprint(loaded())") == "[]\n"


@pytest.mark.parametrize("version", range(plan.migrate.PLAN_OLDEST, plan.migrate.PLAN_VERSION + 1))
def test_a_rip_is_read_converted_and_shown_without_the_sound_code(tmp_path, version):
    """What the page is told of it, its report and saving it, too."""
    assert run(tmp_path, """
import json, sys
from pathlib import Path
from leadertape.rip import reporting
from leadertape.rip.plan import Plan
from leadertape.server import views
plan = Plan.load(Path(sys.argv[1]))
views.summarise(plan, "TEST", Path("/TEST"))
reporting.render_report(plan, dry_run=True)
plan.save(Path(sys.argv[2]))
print(loaded())
""", FIXTURES / f"plan-v{version}.json", tmp_path / "plan.json") == "[]\n"
    assert json.loads((tmp_path / "plan.json").read_text())["version"] == plan.migrate.PLAN_VERSION


def test_the_pages_types_are_made_without_the_sound_code(tmp_path):
    assert run(tmp_path, """
import runpy, sys
sys.argv = ["openapi", sys.argv[1]]
runpy.run_module("leadertape.server.openapi", run_name="__main__")
print(loaded())
""", tmp_path / "api.gen.ts").endswith("\n[]\n")
    assert (tmp_path / "api.gen.ts").stat().st_size > 1000


SERVE = """
import io, re, sys, threading, time
from http.client import HTTPConnection
from leadertape import cli
from leadertape.server import app, webbuild
webbuild.build = lambda: None             # (the test run has built the page already, or doesn't need it)
app.LOAD_SOUND_AFTER_S = float(sys.argv[1])

real, sys.stdout = sys.stdout, io.StringIO()      # (where it says its port)

def ask():
    while not (m := re.search(r"127\\.0\\.0\\.1:(\\d+)/", sys.stdout.getvalue())):
        time.sleep(0.01)
    before = loaded()
    conn = HTTPConnection("127.0.0.1", int(m[1]), timeout=30)
    conn.request("GET", "/api/jobs")
    status = conn.getresponse().status
    after = loaded()
    deadline = time.monotonic() + float(sys.argv[2])
    while "leadertape.rip.sound_code" not in loaded() and time.monotonic() < deadline:
        time.sleep(0.05)
    if "leadertape.rip.sound_code" in sys.modules:       # (there from when its loading starts: this waits for the end)
        import leadertape.rip.sound_code
    print(before, status, after, loaded(), file=real, flush=True)
    import os; os._exit(0)
threading.Thread(target=ask, daemon=True).start()
cli.main(["serve", "--port", "0", "--no-notify", "--folder", sys.argv[3], "--out", sys.argv[4]])
"""


def test_the_server_answers_its_first_request_without_the_sound_code(tmp_path):
    assert run(tmp_path, SERVE, 3600, 0, tmp_path / "in", tmp_path / "out") == "[] 200 [] []\n"


def test_the_server_loads_the_sound_code_once_it_has_answered(tmp_path):
    """So the first waveform or ID of the day doesn't wait for it."""
    out = run(tmp_path, SERVE, 0, 60, tmp_path / "in", tmp_path / "out")
    assert out.startswith("[] 200 ")
    assert out.endswith("['numpy', 'scipy', 'leadertape.rip.sound_code', 'leadertape.sound.cleanup.clean']\n")


def test_two_who_need_the_sound_code_at_once_both_get_it_whole(tmp_path):
    """The first loads it, and the rest wait: none finds a module half made. Each comes in as the server's threads
    do, by a different part."""
    parts = ["track_edges", "waveform", "pipeline", "clean", "recording_cache", "preview", "fitting", "limiter"]
    assert run(tmp_path, """
import importlib, sys, threading
from leadertape.rip import as_json, plan
start, got = threading.Barrier(len(sys.argv) - 1), []
def need(part):
    start.wait()
    code = importlib.import_module("leadertape.rip.sound_code")
    module = getattr(code, part)
    got.append((module, set(vars(module))))
threads = [threading.Thread(target=need, args=[p]) for p in sys.argv[1:]]
[t.start() for t in threads]
[t.join() for t in threads]
print([set(vars(module)) == then for module, then in got])
""", *parts) == f"{[True] * len(parts)}\n"


def test_the_sound_modules_export_the_types_they_always_did():
    """The same class or table in both places, so one made in either is an instance of the other's."""
    for module, names in ((clean, "CleanSpec EqSpec LoudSpec Stage PRESETS NoiseMap TrackCleanStats DEHISS_DB EQ_DB"),
                          (clicks, "Marked MARK_VERSION"), (wow, "WowReading cents"), (speed, "SpeedReading"),
                          (track_edges, "Segment Candidate"), (rig, "speed_mismatch SPEEDS")):
        for name in names.split():
            assert getattr(module, name) is getattr(sound_types, name), f"{module.__name__}.{name}"
    assert clicks.LEVELS is sound_types.CLICK_LEVELS and clean.crackle.LEVELS is sound_types.CRACKLE_LEVELS
    assert clean.plan is sound_types.plan_stages and speed.agree is sound_types.agreed_speed


def test_a_plan_saves_numpys_numbers_as_its_own(tmp_path):
    """What measures the sound gives numpy's numbers: they're saved as Python's, and an array isn't."""
    got = as_json.dump({"a": np.float64(0.1), "b": np.float32(0.5), "c": np.int64(3), "d": np.bool_(True),
                      "e": np.zeros(3), "f": (np.float64(1), {np.int64(2), 1}), "g": 0.1})
    assert json.dumps(got) == '{"a": 0.1, "b": 0.5, "c": 3, "d": true, "e": null, "f": [1.0, [1, 2]], "g": 0.1}'
