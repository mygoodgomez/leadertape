"""The home page's pictures of Leadertape's icon, made from the icon itself (mac/icon/Leadertape.icon):

    python3 site/icons.py            # writes public/logo.svg, and on a Mac public/icon.png
    python3 site/icons.py --check    # says whether public/logo.svg is the icon as it is now (site/check.sh runs it)

- public/logo.svg: the icon as macOS 14 and 15 draw it, flat (Liquid Glass has no equivalent on a web page), as
  mac/icon/render.swift draws it: the background and the layers, back to front, on the plate, cut to its outline (the
  same outline, read from render.swift). In its dark colours too, with prefers-color-scheme. The page's logo and its
  favicon.
- public/icon.png: the same in its light colours, square to the edges (iOS rounds a touch icon's corners itself), 512
  pixels: the Apple touch icon and the link preview's picture. Drawn by macOS's own SVG renderer (site/icon-png.swift),
  so only on a Mac.

What it reads of icon.json, as render.swift does: the background's colour; each layer's colour, opacity and whether
it's hidden, by default and in the dark appearance (each layer's default colour is the one in its SVG). Make them
again after changing the icon.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
ICON = ROOT / "mac" / "icon" / "Leadertape.icon"
RENDER = ROOT / "mac" / "icon" / "render.swift"
LOGO = SITE / "public" / "logo.svg"
PNG = SITE / "public" / "icon.png"
PNG_SIZE = 512
PLATE = (100, 824)            # the plate's corner and size in the 1024 canvas: Apple's pre-Tahoe icon grid


def fail(message: str):
    sys.exit(f"site/icons.py: {message}")


def specialized(d: dict, key: str, appearance: str | None):
    """A property in an appearance (None: by default), falling back to its default, as Icon Composer does."""
    specs = d.get(f"{key}-specializations", [])
    default = d.get(key, next((s["value"] for s in specs if "appearance" not in s), None))
    if appearance is None:
        return default
    return next((s["value"] for s in specs if s.get("appearance") == appearance), default)


def hex_colour(s: str) -> str:
    """Icon Composer's "srgb:r,g,b,a" or "gray:w,a", opaque, as #rrggbb."""
    space, _, values = s.partition(":")
    c = [float(v) for v in values.split(",")]
    if space == "srgb" and len(c) == 4:
        r, g, b, a = c
    elif space == "gray" and len(c) == 2:
        (r, a), g, b = c, c[0], c[0]
    else:
        fail(f"icon.json has a colour this can't draw: {s}")
    if a != 1:
        fail(f"icon.json has a colour that isn't opaque: {s}")
    return "#" + "".join(f"{round(v * 255):02x}" for v in (r, g, b))


def solid(fill) -> str | None:
    if fill is None:
        return None
    if not isinstance(fill, dict) or "solid" not in fill:
        fail(f"icon.json has a fill that isn't a solid colour: {fill}")
    return hex_colour(fill["solid"])


def inner(svg: str, name: str, suffix: str, colour: str | None) -> tuple[str, str]:
    """An asset's drawing without its <svg> and comments, its ids made its own, in `colour` if given: its <defs>
    (put at the top of the SVG made, where macOS's renderer finds them) and the rest."""
    m = re.search(r"<svg\b[^>]*>(.*)</svg>", svg, re.S)
    if not m:
        fail(f"Assets/{name} isn't an SVG")
    body = re.sub(r"<!--.*?-->", "", m.group(1), flags=re.S).strip()
    body = re.sub(r'\bid="([^"]+)"', rf'id="\1-{suffix}"', body)
    body = re.sub(r"url\(#([^)]+)\)", rf"url(#\1-{suffix})", body)
    if colour:
        body = re.sub(r'\b(fill|stroke)="#[0-9a-fA-F]{3,6}"', rf'\1="{colour}"', body)
    defs = "".join(re.findall(r"<defs>(.*?)</defs>", body, re.S))
    body = re.sub(r"<defs>.*?</defs>", "", body, flags=re.S)
    tidy = lambda text, indent: "\n".join(indent + line.strip() for line in text.splitlines() if line.strip())
    return tidy(defs, "  "), tidy(body, "      ")


def drawing(appearance: str | None, suffix: str) -> tuple[str, str, str]:
    """The background's colour, the layers back to front, and their defs, in one appearance."""
    doc = json.loads((ICON / "icon.json").read_text())
    background = solid(specialized(doc, "fill", appearance))
    if background is None:
        fail("icon.json has no background colour")
    layers, defs = [], []
    for group in reversed(doc.get("groups", [])):
        if specialized(group, "hidden", appearance):
            continue
        for layer in reversed(group.get("layers", [])):
            if specialized(layer, "hidden", appearance) or "image-name" not in layer:
                continue
            name = layer["image-name"]
            svg = (ICON / "Assets" / name).read_text()
            if 'viewBox="0 0 1024 1024"' not in svg:
                fail(f"Assets/{name} isn't drawn on the 1024 canvas")
            opacity = 1.0
            for o in (specialized(group, "opacity", appearance), specialized(layer, "opacity", appearance)):
                opacity *= 1 if o is None else o
            colour = solid(specialized(layer, "fill", appearance))
            its_defs, body = inner(svg, name, f"{Path(name).stem}-{suffix}", colour)
            at = f' opacity="{opacity:g}"' if opacity != 1 else ""
            layers.append(f"    <g{at}>\n{body}\n    </g>")
            if its_defs:
                defs.append(its_defs)
    return background, "\n".join(layers), "\n".join(defs)


def plate_outline() -> str:
    m = re.search(r'<path d="([^"]+)"', RENDER.read_text())
    if not m:
        fail("render.swift has no plate outline (its plateSVG's path)")
    return m.group(1)


def placed(background: str, layers: str, cls: str = "") -> str:
    at, size = PLATE
    k = size / 1024
    c = f' class="{cls}"' if cls else ""
    return (f'<g{c}>\n  <rect x="{at}" y="{at}" width="{size}" height="{size}" fill="{background}"/>\n'
            f'  <g transform="translate({at} {at}) scale({k:.7g})">\n{layers}\n  </g>\n</g>')


def svg(defs: list[str], body: str, head: str = "") -> str:
    at, size = PLATE
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{at} {at} {size} {size}" width="{size}" height="{size}">\n'
            + head + "<defs>\n" + "\n".join(d for d in defs if d) + "\n</defs>\n" + body + "\n</svg>\n")


def logo() -> str:
    """The plate, cut to its outline, in its light colours, and in its dark ones with prefers-color-scheme."""
    (lb, ll, ld), (db, dl, dd) = drawing(None, "light"), drawing("dark", "dark")
    head = ("<!-- Made by site/icons.py from mac/icon/Leadertape.icon: make it again rather than editing it. -->\n"
            "<style>.dark { display: none } "
            "@media (prefers-color-scheme: dark) { .light { display: none } .dark { display: inline } }</style>\n")
    clip = f'  <clipPath id="plate"><path d="{plate_outline()}"/></clipPath>'
    body = f'<g clip-path="url(#plate)">\n{placed(lb, ll, "light")}\n{placed(db, dl, "dark")}\n</g>'
    return svg([clip, ld, dd], body, head)


def square() -> str:
    """The plate square to its edges, in its light colours: for the PNG."""
    background, layers, defs = drawing(None, "light")
    return svg([defs], placed(background, layers))


def main(argv: list[str]) -> int:
    if argv == ["--check"]:
        if not LOGO.is_file() or LOGO.read_text() != logo():
            print("site/icons.py: public/logo.svg isn't the icon as it is now: run python3 site/icons.py", file=sys.stderr)
            return 1
        return 0
    if argv:
        print(__doc__.split("\n\n")[0], file=sys.stderr)
        return 2
    LOGO.write_text(logo())
    print(LOGO)
    if sys.platform != "darwin":
        print(f"site/icons.py: {PNG.name} is drawn by macOS's SVG renderer: not made here", file=sys.stderr)
        return 0
    with tempfile.TemporaryDirectory(prefix="leadertape-icon-") as folder:
        svg = Path(folder) / "square.svg"
        svg.write_text(square())
        subprocess.run(["swift", str(SITE / "icon-png.swift"), str(svg), str(PNG_SIZE), str(PNG)], check=True)
    print(PNG)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
