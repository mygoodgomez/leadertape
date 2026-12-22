#!/bin/bash
# Whether the app's ffmpeg and ffprobe have all they load, and all the engine asks them for (issue #154). They share one
# copy of ffmpeg's libraries, kept beside them (bin/ and lib/), so they load macOS's own libraries and the app's own, and
# nothing else; and ffmpeg is built without what Leadertape never asks for (mac/build-ffmpeg.sh):
#
#   mac/check-ffmpeg.sh [APP | FOLDER]   # APP is dist/Leadertape.app unless given; exits 1 saying what's wrong
#
# FOLDER is one with bin/ and lib/ in it: what mac/build-ffmpeg.sh makes, which runs this on it. mac/build.sh runs it
# on each app it makes, once it's signed, and mac/check.sh on the one it checks. It needs no window. It sees that:
#
# - each library they load, and those load in turn, is macOS's own (/usr/lib, /System), or is there in lib/, named by
#   where it is from the file that loads it (@loader_path/../lib/…), so it's found wherever the app is;
# - no other place is named: not by a library as its own name (its id), nor as one to look in (an rpath);
# - lib/ holds those libraries once each, and nothing else: no copy under another name, no link;
# - both programs start. Signed with the hardened runtime, they do only if macOS lets them load the libraries as
#   they're signed; and neither has a part that isn't under the LGPL.
#
# And of an app, by its own Python, with nothing of the person's own:
#
# - ffmpeg has every encoder, muxer, demuxer and filter the engine names, read out of the engine's source in the app:
#   what each -c:a, -f, -af and -vf is given, followed through the engine's own functions and names to the words
#   themselves. There's no list to keep, and what can't be followed fails, so nothing's passed over. (One thing it can't
#   see: a filter that's in the middle of another's text only once the engine runs.)
# - the engine makes each of its formats with it, at each quality, and a PNG and a JPEG, and reads them back: which
#   muxer and encoder a file's name asks for (.m4a, .jpg) isn't in the source.
#
# What it can read isn't in the source at all, as people drop all kinds of files: the tests see that
# (tests/test_release.py runs those that open recordings and covers with the app's own ffmpeg).

set -euo pipefail
FFMPEG=${1:-$(cd "$(dirname "$0")/.." && pwd)/dist/Leadertape.app}
APP=
[ ! -d "$FFMPEG/Contents/Resources" ] || { APP=$FFMPEG; FFMPEG=$FFMPEG/Contents/Resources; }
[ -x "$FFMPEG/bin/ffmpeg" ] && [ -x "$FFMPEG/bin/ffprobe" ] || { echo "There's no ffmpeg and ffprobe in $FFMPEG/bin." >&2; exit 2; }
wrong() { echo "$*" >&2; exit 1; }

# names FILE: what a program or library names to be loaded, a line each: "LC_LOAD_DYLIB /usr/lib/libz.1.dylib".
names() {
  otool -l "$1" | awk '$1 == "cmd" { cmd = $2 }
    cmd ~ /DYLIB$|RPATH$/ && ($1 == "name" || $1 == "path") { sub(/^ *(name|path) /, ""); sub(/ \(offset [0-9]+\)$/, ""); print cmd, $0 }'
}

own=() used=
for f in "$FFMPEG"/lib/*; do
  [ -f "$f" ] && [ ! -L "$f" ] || wrong "$f isn't a library: lib/ holds each of ffmpeg's once, and nothing else."
  own+=("$f")
done
for f in "$FFMPEG/bin/ffmpeg" "$FFMPEG/bin/ffprobe" "${own[@]}"; do
  loads=$(names "$f")
  [ -n "$loads" ] || wrong "$f names nothing it loads: it isn't a program or library."
  while read -r cmd name; do
    lib=${name#@loader_path/../lib/}
    case $cmd in
      LC_RPATH) wrong "$f looks for libraries in $name: each is to be named by where it is." ;;
      LC_ID_DYLIB) [ "$name" = "@loader_path/../lib/$(basename "$f")" ] || wrong "$f is named $name, not by where it is in lib/." ;;
      *)
        case $name in
          */../lib/*/*) wrong "$f loads $name, which isn't macOS's own or in lib/." ;;
          /usr/lib/* | /System/*) ;;
          @loader_path/../lib/*)
            [ -f "$FFMPEG/lib/$lib" ] || wrong "$f loads $lib, which isn't in $FFMPEG/lib."
            used="$used $lib " ;;
          *) wrong "$f loads $name, which isn't macOS's own or in lib/." ;;
        esac ;;
    esac
  done <<<"$loads"
done
for f in "${own[@]}"; do
  [[ $used == *" $(basename "$f") "* ]] || wrong "$f is loaded by nothing: a copy too many."
done
for p in ffmpeg ffprobe; do
  about=$("$FFMPEG/bin/$p" -hide_banner -buildconf 2>&1) || wrong "$p doesn't start: $about"
  ! grep -q -e --enable-gpl -e --enable-nonfree <<<"$about" || wrong "$p isn't built under the LGPL: $about"
done
echo "ffmpeg and ffprobe start, and load macOS's own libraries and ${#own[@]} of the app's own: $(cd "$FFMPEG/lib" && echo *)"
[ -n "$APP" ] || exit 0

T=$(mktemp -d "${TMPDIR%/}/leadertape-ffmpeg.XXXXXX")
trap 'rm -rf "$T"' EXIT
FFMPEG=$(cd "$FFMPEG" && pwd)
PATH=$FFMPEG/bin:/usr/bin:/bin LEADERTAPE_HOME=$T LEADERTAPE_CACHE=$T/cache LEADERTAPE_ENV=$T/.env \
  "$FFMPEG/python/bin/python3" -I -B - <<'PY'
import ast
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import leadertape
from leadertape import LeadertapeError
from leadertape.rip import art, output
from leadertape.sound import audio
from leadertape.sound.cleanup import clean

OWN = Path(leadertape.__file__).resolve().parent            # the engine, every package of it
CODEC, FILTER = ("-c", "-codec", "-acodec", "-vcodec"), ("-af", "-vf", "-filter", "-filter_complex", "-lavfi")
asks = {}              # (kind, name): where the engine first asks for it
trees = {path: ast.parse(path.read_text("utf-8")) for path in sorted(OWN.rglob("*.py"))}
functions = {}         # by name, the engine's functions of that name: a call may be of any of them
for path, tree in trees.items():
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            functions.setdefault(node.name, []).append((path, node))


class Unread(Exception):
    pass


def bind(f, call, where):
    """What each parameter of `f` is given by `call`: (nodes, where they're written)."""
    names = [p.arg for p in f.args.posonlyargs + f.args.args]
    if names[:1] == ["self"]:
        names = names[1:]
    defaults = dict(zip(reversed(names), ([d] for d in reversed(f.args.defaults))))
    given = {**defaults, **{n: [a] for n, a in zip(names, call.args)}, **{k.arg: [k.value] for k in call.keywords}}
    if f.args.vararg:
        given[f.args.vararg.arg] = call.args[len(names):]
    return {n: (nodes, where) for n, nodes in given.items()}


def strings(node, where, seen=()):
    """Every string `node` can be, followed through the engine's own names and functions, with what's worked out as it
    runs (a number, say) as "\0". `where`: the file, the function and what its parameters are given."""
    path, function, given = where

    def each(nodes):
        return [s for n in nodes for s in strings(n, where, seen)]

    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        return ["".join(p.value if isinstance(p, ast.Constant) else "\0" for p in node.values)]
    if isinstance(node, (ast.List, ast.Tuple)):
        return each(node.elts)
    if isinstance(node, ast.Starred):
        return strings(node.value, where, seen)
    if isinstance(node, ast.IfExp):
        return each([node.body, node.orelse])
    if isinstance(node, ast.BoolOp):
        return each(node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        if isinstance(node.left, (ast.List, ast.ListComp)) or isinstance(node.right, (ast.List, ast.ListComp)):
            return each([node.left, node.right])
        return [a + b for a in strings(node.left, where, seen) for b in strings(node.right, where, seen)]
    if isinstance(node, ast.ListComp):
        return strings(node.elt, where, seen)
    if isinstance(node, ast.Attribute) and node.attr == "codec":                # an output.Format's
        return [f.codec.format(bits=b) for f in output.FORMATS.values() for b in output.BITS]
    if isinstance(node, ast.Call):
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        if name == "format":
            return strings(node.func.value, where, seen)
        if name == "join":
            return each(node.args)
        if name in functions:
            return [s for home, f in functions[name] if (home, f) not in seen
                    for r in ast.walk(f) if isinstance(r, ast.Return) and r.value is not None
                    for s in strings(r.value, (home, f, bind(f, node, where)), (*seen, (home, f)))]
    if isinstance(node, ast.Name):
        if (function, node.id) in seen:
            return []                                                           # itself, with something added
        if node.id in given:
            nodes, there = given[node.id]
            return [s for n in nodes for s in strings(n, there, seen)]
        scope = list(ast.walk(function or trees[path]))
        set_to = [n.value for n in scope if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and n.value and any(
            getattr(t, "id", "") == node.id for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
        set_to += [n.args[-1] for n in scope if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                   and n.func.attr in ("append", "extend", "insert") and getattr(n.func.value, "id", "") == node.id]
        if set_to:
            return [s for n in set_to for s in strings(n, where, (*seen, (function, node.id)))]
    raise Unread(ast.unparse(node))


def wants(kind, names, path, node):
    for name in names:
        if not re.fullmatch(r"[a-z0-9_]+", name):
            raise Unread(name.replace("\0", "{…}"))
        asks.setdefault((kind, name), f"{path.relative_to(OWN.parent)}, line {node.lineno}")


def filters(chain):
    """The filters a chain names: "volume=2dB,anull" is volume and anull."""
    for part in re.split(r"(?<!\\)[,;]", chain):
        yield re.sub(r"^(\s*\[[^]]*\])+|\s", "", part).partition("=")[0].partition("@")[0]


problems = []
for path, tree in trees.items():
    inside = {}                                 # each node's function
    for f in ast.walk(tree):
        if isinstance(f, ast.FunctionDef):
            inside.update({n: f for n in ast.walk(f)})          # the innermost last, as walk goes outside in
    read = set()
    for node in ast.walk(tree):
        parts = node.elts if isinstance(node, (ast.List, ast.Tuple)) else node.args if isinstance(node, ast.Call) else []
        for i, (flag, value) in enumerate(zip(parts, parts[1:])):
            option = getattr(flag, "value", None) if isinstance(flag, ast.Constant) else None
            option = option if isinstance(option, str) else ""
            if option != "-f" and option.partition(":")[0] not in CODEC + FILTER:
                continue
            read.add(flag)
            try:
                found = strings(value, (path, inside.get(node), {}))
                if not found:
                    raise Unread(ast.unparse(value))
                if option == "-f":
                    before = any(isinstance(p, ast.Constant) and p.value == "-i" for p in parts[i:])
                    wants("demuxer" if before else "muxer", found, path, flag)
                elif option.partition(":")[0] in CODEC:
                    wants("encoder", found, path, flag)
                else:
                    wants("filter", [f for s in found for f in filters(s)], path, flag)
            except Unread as e:
                problems.append(f"{path.relative_to(OWN.parent)}, line {flag.lineno}: what {option} is given can't be "
                                f"read from the source ({e}): write it plainly, or teach mac/check-ffmpeg.sh to read it")
    for node in ast.walk(tree):                 # an option anywhere else: put together some other way
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in read \
                and (node.value.partition(":")[0] in CODEC + FILTER):
            problems.append(f"{path.relative_to(OWN.parent)}, line {node.lineno}: {node.value} with nothing after it")


def ffmpeg(*args, **more):
    return subprocess.run(["ffmpeg", "-hide_banner", *args], capture_output=True, **more)


# What this ffmpeg has, as it lists it: flags, then the name (or names: "matroska,webm"), then what it is.
has = {}
for kind in ("encoder", "muxer", "demuxer", "filter"):
    listed = re.findall(r"^ +[A-Z.|]+ +([a-z0-9_,]+) ", ffmpeg(f"-{kind}s", text=True).stdout, re.M)
    has[kind] = {n for names in listed for n in names.split(",")}
problems += [f"this ffmpeg has no {kind} {name}, which the engine asks for: {where}"
             for (kind, name), where in asks.items() if name not in has[kind]]
if problems:
    sys.exit("\n".join(problems))

# What the source can't say is what a file's name asks for: ".m4a" is a container, ".jpg" a container and an encoder.
# So each kind of file is made, by the engine, and read back by it.
with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    try:
        with wave.open(str(tmp / "sound.wav"), "wb") as w:
            w.setparams((2, 2, 48000, 0, "NONE", ""))
            w.writeframes(bytes(4 * 48000))
        made = 0
        for f in output.FORMATS.values():
            for quality in ([dict(bits=b) for b in output.BITS] if f.lossless
                            else [dict(mp3=q) for q in output.MP3_QUALITIES]):
                audio.encode(tmp / "sound.wav", tmp / f"made{f.ext}", f, sample_rate=44100, **quality)
                info = audio.probe(tmp / f"made{f.ext}")
                seconds = clean.read_segment(tmp / f"made{f.ext}", None, None, info).shape[1] / 44100
                if abs(seconds - 1) > 0.1 or f.lossless and info["bits"] != quality["bits"]:
                    problems.append(f"{f.name}, {quality}: read back as {info}, {seconds:.2f} s")
                made += 1
        picture = tmp / "picture.bmp"           # 2 × 2, 24-bit
        picture.write_bytes(b"BM" + (70).to_bytes(4, "little") + bytes(4) + (54).to_bytes(4, "little") + b"".join(
            n.to_bytes(size, "little") for n, size in ((40, 4), (2, 4), (2, 4), (1, 2), (24, 2), (0, 4), (16, 4)))
            + bytes(16) + bytes(range(16)))
        for cover, kind in ((art.as_cover(picture, tmp / "cover"), "image/png"),
                            (art.thumbnail(picture, tmp / "small.jpg"), "image/jpeg")):
            if art.image_type(cover) != kind or art.image_size(cover) != (2, 2):
                problems.append(f"{cover.name}: {art.image_type(cover)}, {art.image_size(cover)}, not {kind}")
    except LeadertapeError as e:
        problems.append(f"the engine can't make its files with this ffmpeg: {e}")
if problems:
    sys.exit("\n".join(problems))
count = {k: sum(kind == k for kind, _ in asks) for k in has}
print("ffmpeg has all the engine's source asks for: " + ", ".join(f"{n} {k}s" for k, n in count.items())
      + f"; and the engine makes each of its {len(output.FORMATS)} formats with it ({made} files), a PNG and a JPEG")
PY
