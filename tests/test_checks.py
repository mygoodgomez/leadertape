"""checks.sh's choosing: what a change runs (`./checks.sh --what FILE...`), and that what it names by hand is there."""

import ast
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
ALL = "suite; types; page; release; app and swift; mac/check.sh; site"


def what(*files: str) -> str:
    return subprocess.run([ROOT / "checks.sh", "--what", *files], check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("files, runs", [
    (["README.md", "docs/mac-app.md"], "nothing: docs only"),
    (["web/src/Files.tsx", "tests/test_e2e_files.py", "tests/e2e.py"], "suite without the audio's; types; page"),
    (["web/src/index.css"], "suite without the audio's; types; page; site"),
    (["src/leadertape/server/app.py"], "suite; types"),
    (["src/leadertape/sound/cleanup/clean.py", "tests/sound/test_clean.py"], "suite without the browser tests; types"),
    (["src/leadertape/sound/cleanup/clean.py", "web/src/Eq.tsx"], "suite; types; page"),
    (["src/leadertape/something_new.py"], "suite; types"),
    (["mac/build.sh"], "suite without the browser tests; types; release; app and swift; mac/check.sh"),
    (["mac/build.sh", "web/src/ui.tsx"], "suite; types; page; release; app and swift; mac/check.sh"),
    (["CHANGELOG.md"], "release"),
    (["site/src/index.ts"], "site"),
    (["checks.sh"], ALL),
    (["tests/conftest.py"], ALL),
    ([".github/workflows/checks.yml"], ALL),
    (["pyproject.toml"], ALL),
    (["src/leadertape/sound/levels.py", "tests/sound/test_levels.py"], "suite; types"),      # the page shows what it finds
])
def test_what_a_change_runs(files, runs):
    assert what(*files) == runs


PYTEST_FAILED = """\
FAILED tests/test_clean.py::test_a_click_is_repaired - assert 1 == 2
ERROR tests/test_serve.py::test_ctrl_c_stops_it
1 failed, 746 passed, 2 skipped, 1 error in 118.52s (0:01:58)
"""
VITEST_FAILED = """\
   × one tick once started and all only at the end 3ms
 FAIL  src/ticks.test.ts > one tick once started and all only at the end
 FAIL  src/ui.test.ts [ src/ui.test.ts ]
Error: no
 Test Files  2 failed | 1 passed (3)
      Tests  1 failed | 15 passed (16)
   Duration  214ms (transform 98ms, tests 54ms)
"""


@pytest.mark.parametrize("log, counts, names", [
    ("747 passed, 2 skipped in 118.52s (0:01:58)\n", "747 passed, 2 skipped", ""),
    (PYTEST_FAILED, "1 failed, 746 passed, 2 skipped, 1 error", "a_click_is_repaired, ctrl_c_stops_it"),
    (" Test Files  3 passed (3)\n      Tests  56 passed (56)\n   Duration  214ms (tests 54ms)\n", "56 passed", ""),
    (VITEST_FAILED, "1 failed, 15 passed", "one tick once started and all only at the end, src/ui.test.ts"),
    ("> tsc -b\n", "", ""),
])
def test_what_a_step_says(tmp_path, log, counts, names):
    """The counts and the names of what failed, which the status gives, from what pytest and Vitest print."""
    said = tmp_path / "step.log"
    said.write_text(log)
    script = (ROOT / "checks.sh").read_text()
    for name, says in (("counts", counts), ("names", names)):
        function = re.search(rf"^{name}\(\) {{.*?^}}$", script, re.M | re.S)[0]
        got = subprocess.run(["bash", "-c", f'{function}\n{name} "$1"', "-", said], check=True, capture_output=True, text=True)
        assert got.stdout.strip() == says


def test_what_is_named_by_hand_is_there():
    """A file renamed, and not here too, would quietly be left out, or never be."""
    script = (ROOT / "checks.sh").read_text()
    folders = {"src/leadertape/sound/cleanup": "*.py", "tests/sound": "test_*.py"}
    looks = [arg.value for file in (ROOT / "tests").glob("test_e2e_*.py") for node in ast.walk(ast.parse(file.read_text()))
             if isinstance(node, ast.Call) and ast.unparse(node.func) == "pytest.mark.looks" for arg in node.args]
    assert [f for f, files in folders.items() if f not in script or not list((ROOT / f).glob(files))] == []
    looks += next(ast.literal_eval(node.value) for node in ast.parse((ROOT / "tests/conftest.py").read_text()).body
                  if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "EVERY_PAGE")
    assert looks and [f for f in looks if not (ROOT / "web/src" / f).is_file()] == []
