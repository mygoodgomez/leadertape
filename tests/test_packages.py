"""What the engine's packages (src/leadertape/) import of each other, read from the source of their modules and not from
what happens to be loaded: every import in it, one inside a function or for the types alone too."""

import ast
import importlib.util
from pathlib import Path

import pytest

import leadertape

ROOT = Path(leadertape.__file__).parent


def imports(name: str, source: str, is_package: bool = False) -> set[str]:
    """What of Leadertape's a module called `name` imports: the modules, and the names taken from one, as dotted names."""
    package = name if is_package else name.rpartition(".")[0]
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = importlib.util.resolve_name("." * node.level + (node.module or ""), package)
            found |= {f"{base}.{a.name}" for a in node.names}
    return {f for f in found if f.split(".")[0] == "leadertape"}


def engine() -> dict[str, set[str]]:
    """Each of the engine's modules, and those of them it imports."""
    files = {}
    for path in ROOT.rglob("*.py"):
        parts = path.relative_to(ROOT.parent).with_suffix("").parts
        files[".".join(parts).removesuffix(".__init__")] = path
    return {name: {f if f in files else f.rpartition(".")[0]
                   for f in imports(name, path.read_text(), path.name == "__init__.py")} for name, path in files.items()}


def package(name: str) -> str:
    """The package a module is in: "" for one that's loose in src/leadertape/."""
    parts = name.split(".")
    return parts[1] if len(parts) > 1 and (ROOT / parts[1]).is_dir() else ""


def test_the_sound_imports_nothing_from_the_rest():
    """The sound (its cleanup too) knows nothing of rips, the catalogs, recording or the server. Nor does a loose module
    that it imports, which would bring them in."""
    graph = engine()
    todo = [name for name in graph if package(name) == "sound"]
    assert len(todo) > 10
    seen, wrong = set(todo), []
    while todo:
        name = todo.pop()
        for to in graph[name]:
            if package(to) not in ("", "sound"):
                wrong.append(f"{name} imports {to}")
            elif to not in seen:
                seen.add(to)
                todo.append(to)
    assert wrong == []


@pytest.mark.parametrize("source", [
    "from ...rip.plan import Plan",
    "from ...rip import plan as p",
    "import leadertape.rip.plan",
    "def later():\n    from ...rip import plan",
    "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from leadertape.rip.plan import Plan",
])
def test_an_import_is_found_wherever_it_is(source):
    assert {i.removesuffix(".Plan") for i in imports("leadertape.sound.cleanup.clean", source)} == {"leadertape.rip.plan"}
