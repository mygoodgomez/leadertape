#!/bin/bash
# Whether every module the engine imports loads in an app (issue #153). The app ships Python compiled only, but for
# Leadertape's own source (mac/build.sh), so a dependency that reads its own source, or a module left out, would fail
# only there:
#
#   mac/check-modules.sh [APP]     # APP is dist/Leadertape.app unless given; exits 1 naming what doesn't load
#
# Run by the app's own Python, with no window, so with the screen locked too: mac/build.sh runs it on each app it
# makes, and mac/check.sh on the one it checks. There's no list to keep. It reads the source of each of Leadertape's
# modules in the app, and imports every module and every name that source imports, those inside a function too (uvicorn,
# say), which importing Leadertape alone never loads. Then it sees that:
#
# - everything loaded came from the app;
# - the only .py files in its Python are Leadertape's own, so nothing is in it twice;
# - a traceback shows the line of Leadertape's own code, as engine.log does.
#
# What a dependency imports only as it runs is seen by running the engine, which the rest of mac/check.sh does.

set -euo pipefail
APP=${1:-$(cd "$(dirname "$0")/.." && pwd)/dist/Leadertape.app}
PY=$APP/Contents/Resources/python/bin/python3
[ -x "$PY" ] || { echo "There's no app with a Python at $APP." >&2; exit 2; }
# None of the person's own things: everything Leadertape keeps is pointed here.
T=$(mktemp -d "${TMPDIR%/}/leadertape-modules.XXXXXX")
trap 'rm -rf "$T"' EXIT

LEADERTAPE_HOME=$T LEADERTAPE_CACHE=$T/cache LEADERTAPE_ENV=$T/.env "$PY" -I -B - <<'PY'
import ast
import importlib
import importlib.util
import pkgutil
import sys
import traceback
from pathlib import Path

import leadertape

PYTHON = Path(sys.prefix).resolve()
OWN = Path(leadertape.__file__).resolve().parent
problems = []
failed = {}           # by what was raised, as one module missing fails all that import it: who found it so


def load(name, wanted_by):
    """The module, or None if it doesn't load, which is then a problem."""
    try:
        return importlib.import_module(name)
    except Exception as e:                  # whatever it raises: a module that wants its source needn't say ImportError
        failed.setdefault(f"{type(e).__name__}: {e}", []).append(f"{name} doesn't load: {wanted_by}")
        return None


def imports(source, name, package):
    """What a module's source imports, wherever in it: (module, a name taken from it or None, line)."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name, None, node.lineno
        elif isinstance(node, ast.ImportFrom):
            base = importlib.util.resolve_name("." * node.level + (node.module or ""), package)
            for a in node.names:
                yield base, a.name, node.lineno


own = [("leadertape", True)] + [(m.name, m.ispkg) for m in pkgutil.walk_packages(leadertape.__path__, "leadertape.")]
wanted = set()
for name, is_package in own:
    path = OWN.joinpath(*name.split(".")[1:])
    path = path / "__init__.py" if is_package else path.with_suffix(".py")
    if not path.is_file():
        problems.append(f"{name}'s source isn't in the app: a traceback couldn't show its lines")
        continue
    if name != "leadertape.__main__":       # (which would rip)
        load(name, "it's Leadertape's own")
    for base, taken, line in imports(path.read_text("utf-8"), name, name if is_package else name.rpartition(".")[0]):
        by = f"{path.relative_to(OWN.parent)}, line {line}, imports it"
        wanted.add(base)
        module = load(base, by)
        if module and taken and not hasattr(module, taken):       # not a name in it, so a module of its own
            wanted.add(f"{base}.{taken}")
            load(f"{base}.{taken}", by)

for name, module in sorted(sys.modules.items()):
    file = getattr(module, "__file__", None)
    if file and file != "<stdin>" and not Path(file).resolve().is_relative_to(PYTHON):       # (<stdin>: this check)
        problems.append(f"{name} was loaded from outside the app: {file}")

twice = [p for p in PYTHON.rglob("*.py") if not p.is_relative_to(OWN)]
if twice:
    problems.append(f"{len(twice)} .py files that aren't Leadertape's, {twice[0].relative_to(PYTHON)} the first")

try:
    leadertape.macos.place("nowhere", "27")
except KeyError as e:
    frame = traceback.extract_tb(e.__traceback__)[-1]
    line = Path(frame.filename).read_text("utf-8").splitlines()[frame.lineno - 1].strip()
    if not Path(frame.filename).is_relative_to(OWN) or not line or line not in traceback.format_exc():
        problems.append(f"a traceback doesn't show Leadertape's own line:\n{traceback.format_exc()}")

for error, found in failed.items():
    problems.append(f"{error} ({found[0]}{f'; and {len(found) - 1} more like it' if found[1:] else ''})")
if problems:
    sys.exit("\n".join(problems))
others = {n.partition(".")[0] for n in wanted} - {"leadertape"} - set(sys.stdlib_module_names)
print(f"{len(own)} modules of Leadertape's and the {len(wanted)} their source imports load, {len(sys.modules)} in all, "
      f"from the app alone (with {', '.join(sorted(others))}); a traceback shows Leadertape's lines")
PY
