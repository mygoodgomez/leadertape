"""checks.sh: what a change runs (`./checks.sh --what FILE...`), what it says of each step, and that what it names by hand is
there."""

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
    (["scripts/checks/setup.sh"], ALL),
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


@pytest.mark.parametrize("last, passes", [
    ("true", True),
    ("false", False),
    ("exit 3", False),
    ("./not-there", False),
    ("kill -KILL 0", False),                 # its whole process group, so it says nothing of how it went
])
def test_a_step_that_fails_after_the_rest_is_said_to(tmp_path, last, passes):
    """mac/check.sh runs last, once the rest have been gathered, so it's numbered from 0 again, as the app's build was: how
    that went isn't taken for how this did. One that didn't pass isn't kept as passed, or it would never run again."""
    script = (ROOT / "checks.sh").read_text()
    functions = "\n".join(re.search(rf"^{name}\(\) {{.*?^}}$", script, re.M | re.S)[0]
                          for name in ("counts", "names", "beside", "gather"))
    run = f"""set -euo pipefail
WORK=$1 PASSED=$1/passed STEPS=() NAMES=() COMMANDS=() results=() failures=() failed=0
took() {{ echo 0:00; }}
{functions}
beside "app and swift" true
beside "suite" bash -c "exit 1"
gather
beside "mac/check.sh" bash -c "$2"
gather
printf 'ok %s\\n' "${{results[@]}}"
printf 'failed %s\\n' "${{failures[@]}}"
"""
    got = subprocess.run(["/bin/bash", "-c", run, "-", tmp_path, last], check=True, capture_output=True, text=True).stdout
    said = [line for line in got.splitlines() if line.startswith(("ok ", "failed "))]
    assert said == (["ok app and swift: ok", "ok mac/check.sh: ok", "failed suite: FAILED"] if passes else
                    ["ok app and swift: ok", "failed suite: FAILED", "failed mac/check.sh: FAILED"])
    kept = [line.split("\t")[0] for line in (tmp_path / "passed").read_text().splitlines()]
    assert kept == ["app and swift"] + ["mac/check.sh"] * passes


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


@pytest.mark.parametrize("quota, available, expected", [
    ("max 100000", 8, 8), ("400000 100000", 24, 4), ("50000 100000", 6, 1), ("400000 100000", 2, 2),
])
def test_workers_respect_the_cpu_quota_and_affinity(tmp_path, quota, available, expected):
    import runpy
    workers = runpy.run_path(str(ROOT / "scripts/checks/workers.py"))["workers"]
    assert workers(tmp_path, available) == available
    (tmp_path / "cpu.max").write_text(quota)
    assert workers(tmp_path, available) == expected


def test_plan_for_the_host():
    """The same change asks for the app on a Mac. On Linux the release tests report their own skips."""
    script = (ROOT / "checks.sh").read_text()
    functions = "\n".join(re.search(rf"^{name}\(\) {{.*?^}}$", script, re.M | re.S)[0]
                          for name in ("choose", "what", "platform_plan"))
    for os_name in ("Darwin", "Linux"):
        command = functions + '\nOS=$1 CONTEXT=checks; choose mac/build.sh; platform_plan; echo "app=$app"'
        output = subprocess.check_output(["bash", "-c", command, "-", os_name], text=True)
        assert "release" in output
        if os_name == "Linux":
            assert "Mac only: app and swift; mac/check.sh" in output
            assert output.endswith("app=false\n")
        else:
            assert "Mac only" not in output and output.endswith("app=true\n")


@pytest.fixture
def check_pr(tmp_path, monkeypatch):
    """A local Git remote and a stand-in for gh. Only a test of the site to run, so no downloads."""
    import os

    repo = tmp_path / "repo"
    repo.mkdir()
    tools = tmp_path / "bin"
    tools.mkdir()

    def executable(file, body):
        file.write_text("#!/bin/bash\nset -eu\n" + body)
        file.chmod(0o755)

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.invalid")
    git("config", "commit.gpgsign", "false")
    git("commit", "--allow-empty", "-qm", "First")
    git("remote", "add", "origin", str(repo))
    git("switch", "-qc", "site-test")
    (repo / "site").mkdir()
    executable(repo / "site/check.sh", """
echo "$PWD" >> "$CHECK_TEST/runs"
test "$LEADERTAPE_HOME" != "$HOME"
if [ "$CHECK_OS" = Linux ]; then
  test "$TMPDIR/home" = "$LEADERTAPE_HOME"
  echo "$TMPDIR" >> "$CHECK_TEST/temp"
fi
test ! -f "$CHECK_TEST/fail"
""")
    git("add", "site/check.sh")
    git("commit", "-qm", "Site")
    executable(tools / "pgrep", "exit 1\n")
    executable(tools / "uname", 'echo "$CHECK_OS"\n')
    executable(tools / "gh", r'''
case "$*" in
  *headRefOid*) git rev-parse site-test ;;
  *headRefName*) printf 'OPEN\tsite-test\ttest/repo\tfalse\n' ;;
  api*) test ! -f "$CHECK_TEST/read-only"; echo "$*" >> "$CHECK_TEST/statuses" ;;
  *) exit 99 ;;
esac
''')
    monkeypatch.setenv("CHECK_TEST", str(tmp_path))
    monkeypatch.setenv("CHECK_OS", "Linux")
    monkeypatch.setenv("LEADERTAPE_CHECKS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    monkeypatch.delenv("LEADERTAPE_CHECK_WORKERS", raising=False)

    def run(*args, code=0):
        result = subprocess.run([ROOT / "checks.sh", *args], cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        assert result.returncode == code, result.stdout
        return result.stdout

    return run, git


def test_a_plan_and_local_check_never_post(check_pr, tmp_path):
    run, git = check_pr
    assert "Checks on Linux: site" in run("--plan", "1")
    assert not (tmp_path / "runs").exists()
    assert "site: ok" in run("--local", "main")
    assert (tmp_path / "runs").read_text().strip() == str((tmp_path / "repo").resolve())
    assert not (tmp_path / "statuses").exists()
    assert git("status", "--porcelain") == ""


def test_results_belong_to_the_platform_and_commit(check_pr, tmp_path, monkeypatch):
    run, git = check_pr
    first = git("rev-parse", "HEAD")
    assert "site: ok" in run("1")
    assert "site passed on this commit before" in run("1")
    assert len((tmp_path / "runs").read_text().splitlines()) == 1
    lines = (tmp_path / "statuses").read_text().splitlines()
    assert len(lines) == 4
    assert all(f"/statuses/{first}" in line and "context=Checks on Linux" in line for line in lines)
    assert "state=pending" in lines[0] and "state=success" in lines[1]
    (tmp_path / "fail").touch()
    assert "site: FAILED" in run("--all", "1", code=1)
    assert "state=failure" in (tmp_path / "statuses").read_text().splitlines()[-1]
    (tmp_path / "fail").unlink()
    assert "site: ok" in run("1")  # the previous success was invalidated by --all
    git("commit", "--allow-empty", "-qm", "Next")
    assert "site: ok" in run("1")
    monkeypatch.setenv("CHECK_OS", "Darwin")
    assert "site: ok" in run("1")
    last = (tmp_path / "statuses").read_text().splitlines()[-1]
    assert "context=Checks on a Mac" in last and git("rev-parse", "HEAD") in last
    assert not any(Path(p).exists() for p in (tmp_path / "runs").read_text().splitlines())
    assert not any(Path(p).exists() for p in (tmp_path / "temp").read_text().splitlines())


def test_an_unavailable_mac_check_cant_pass(check_pr, tmp_path, monkeypatch):
    run, git = check_pr
    repo = tmp_path / "repo"
    (repo / "mac").mkdir()
    (repo / "mac/build.sh").write_text("# test only\n")
    git("add", "mac/build.sh")
    git("commit", "-qm", "App")
    monkeypatch.setenv("CHECK_OS", "Darwin")
    # uname in this fixture always answers Darwin, including for the machine architecture.
    for name in ("swift", "hdiutil", "codesign"):
        tool = tmp_path / "bin" / name
        tool.write_text("#!/bin/bash\nexit 1\n")
        tool.chmod(0o755)
    assert "require Apple silicon" in run("1", code=1)
    assert "state=error" in (tmp_path / "statuses").read_text().splitlines()[-1]
    assert not (tmp_path / "runs").exists()


def test_a_read_only_github_login_still_checks_the_exact_commit(check_pr, tmp_path):
    run, git = check_pr
    (tmp_path / "read-only").touch()
    log = run("1", code=2)
    assert "site: ok" in log and "No final status posted" in log
    assert git("rev-parse", "HEAD") in log
    assert not (tmp_path / "statuses").exists()
    assert not Path((tmp_path / "runs").read_text().strip()).exists()
