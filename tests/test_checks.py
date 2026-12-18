"""checks.sh's choosing: what a change runs (`./checks.sh --what FILE...`), and that what it names by hand is there."""

import ast
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
ALL = "suite; types; release; app and swift; mac/check.sh; site"


def what(*files: str) -> str:
    return subprocess.run([ROOT / "checks.sh", "--what", *files], check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("files, runs", [
    (["README.md", "docs/mac-app.md"], "nothing: docs only"),
    (["web/src/Files.tsx", "tests/test_e2e.py"], "suite without the audio's; types"),
    (["web/src/index.css"], "suite without the audio's; types; site"),
    (["src/leadertape/server/app.py"], "suite; types"),
    (["src/leadertape/clean.py", "tests/test_clean.py"], "suite without the browser tests; types"),
    (["src/leadertape/clean.py", "web/src/Eq.tsx"], "suite; types"),
    (["src/leadertape/something_new.py"], "suite; types"),
    (["tools/listen/serve.py", "tests/test_listen.py"], "suite without the browser tests; types"),
    (["mac/build.sh"], "suite without the browser tests; types; release; app and swift; mac/check.sh"),
    (["mac/build.sh", "web/src/ui.tsx"], "suite; types; release; app and swift; mac/check.sh"),
    (["CHANGELOG.md"], "release"),
    (["site/src/index.ts"], "site"),
    (["checks.sh"], ALL),
    (["tests/conftest.py"], ALL),
    ([".github/workflows/checks.yml"], ALL),
    (["pyproject.toml"], ALL),
])
def test_what_a_change_runs(files, runs):
    assert what(*files) == runs


def test_what_is_named_by_hand_is_there():
    """A file renamed, and not here too, would quietly be left out, or never be."""
    script = (ROOT / "checks.sh").read_text()
    tests = re.search(r'^AUDIO_TESTS="(.*)"$', script, re.M)[1].split()
    modules = re.search(r"^AUDIO_ONLY='src/leadertape/\((.*)\)\\.py'$", script, re.M)[1].split("|")
    looks = [arg.value for node in ast.walk(ast.parse((ROOT / "tests/test_e2e.py").read_text()))
             if isinstance(node, ast.Call) and ast.unparse(node.func) == "pytest.mark.looks" for arg in node.args]
    assert tests and modules and looks
    named = [f"tests/test_{t}.py" for t in tests] + [f"src/leadertape/{m}.py" for m in modules] + [f"web/src/{f}" for f in looks]
    assert [f for f in named if not (ROOT / f).is_file()] == []
