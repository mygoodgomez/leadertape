"""Copies programs (Homebrew's ffmpeg and ffprobe, for B0's spike) into an app, with every library they load that
isn't macOS's own, and points each at its copy, so the app runs on a Mac without Homebrew.

    python3 bundle_dylibs.py <bin folder> <lib folder> /opt/homebrew/bin/ffmpeg /opt/homebrew/bin/ffprobe

The programs go in <bin folder>, the libraries in <lib folder>; both are then signed again (spike.sh does that).
"""

import shutil
import subprocess
import sys
from pathlib import Path

SYSTEM = ("/usr/lib/", "/System/")


def deps(path: Path) -> list[str]:
    out = subprocess.run(["otool", "-L", str(path)], capture_output=True, text=True, check=True).stdout
    return [line.strip().split(" (")[0] for line in out.splitlines()[1:] if line.strip()]


def rpaths(path: Path) -> list[Path]:
    out = subprocess.run(["otool", "-l", str(path)], capture_output=True, text=True, check=True).stdout.splitlines()
    found = []
    for i, line in enumerate(out):
        if line.strip() == "cmd LC_RPATH":
            found.append(out[i + 2].strip().split(" ")[1])
    return [Path(p.replace("@loader_path", str(path.parent)).replace("@executable_path", str(path.parent))) for p in found]


def resolve(name: str, by: Path) -> Path | None:
    """Where a dependency named in `by` really is: None for macOS's own."""
    if name.startswith(SYSTEM):
        return None
    if name.startswith("@loader_path/"):
        return (by.parent / name.removeprefix("@loader_path/")).resolve()
    if name.startswith("@rpath/"):
        for r in rpaths(by):
            if (r / name.removeprefix("@rpath/")).exists():
                return (r / name.removeprefix("@rpath/")).resolve()
        raise SystemExit(f"{by}: can't find {name}")
    return Path(name).resolve()


def main() -> None:
    bin_dir, lib_dir, *programs = map(Path, sys.argv[1:])
    bin_dir.mkdir(parents=True, exist_ok=True)
    lib_dir.mkdir(parents=True, exist_ok=True)
    rel = lib_dir.relative_to(bin_dir.parent)
    todo = [(Path(p).resolve(), bin_dir / Path(p).name) for p in programs]
    copied: dict[Path, Path] = {}
    while todo:
        src, dest = todo.pop()
        if src in copied:
            continue
        shutil.copy2(src, dest)
        dest.chmod(0o755)
        copied[src] = dest
        for name in deps(src):
            real = resolve(name, src)
            if real is None:
                continue
            if real == src:                                    # its own name
                subprocess.run(["install_name_tool", "-id", f"@loader_path/{dest.name}", str(dest)], check=True,
                               capture_output=True)
                continue
            target = lib_dir / real.name
            here = f"@loader_path/{real.name}" if dest.parent == lib_dir else f"@loader_path/../{rel}/{real.name}"
            subprocess.run(["install_name_tool", "-change", name, here, str(dest)], check=True, capture_output=True)
            todo.append((real, target))
    print(f"{len(programs)} programs and {len(copied) - len(programs)} libraries copied")


if __name__ == "__main__":
    main()
