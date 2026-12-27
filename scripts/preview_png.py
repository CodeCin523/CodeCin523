#!/usr/bin/env python3
"""Rasterise a rendered preview to PNG, roughly as GitHub would show it.

A local helper only. The workflow does not run this. It understands the
small markdown subset the variants actually use, renders text through
ImageMagick's Pango delegate and composites any referenced SVG inline.
It approximates GitHub's styling; it is not a browser.

    python scripts/preview_png.py previews/story.md
    python scripts/preview_png.py previews/story.md --dark
"""

from __future__ import annotations

import argparse
import html
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIDTH = 880          # GitHub's readme column, near enough
PAD = 36
SCALE = 2            # supersample, then halve: kills subpixel fringing

SANS, MONO = "Liberation Sans", "Liberation Mono"

LIGHT = dict(bg="#ffffff", fg="#1f2328", muted="#59636e", link="#0969da",
             rule="#d1d9e0", panel="#f6f8fa", inline="#eff1f3")
DARK = dict(bg="#0d1117", fg="#e6edf3", muted="#9198a1", link="#4493f8",
            rule="#3d444d", panel="#151b23", inline="#262c36")


def sc(value: float) -> float:
    return value * SCALE


def dark_svg(path: Path, tmp: Path) -> Path:
    """Unwrap the prefers-color-scheme block so a rasteriser honours it."""
    text = path.read_text(encoding="utf-8")
    swapped = re.sub(r"  @media \(prefers-color-scheme: dark\) \{\n(.*?)\n  \}\n",
                     lambda m: m.group(1) + "\n", text, flags=re.S)
    if swapped == text:
        return path
    out = tmp / f"dark_{path.name}"
    out.write_text(swapped, encoding="utf-8")
    return out


def sh(args: list[str]) -> None:
    subprocess.run(args, check=True, capture_output=True)


def inline(text: str, t: dict) -> str:
    """Markdown inline syntax to Pango markup."""
    text = re.sub(r"<br\s*/?>", " ", text)
    # Pango's reader un-escapes entities before parsing, so any real HTML
    # has to go rather than be escaped. Anchors become markdown links and
    # are picked up below; everything else is dropped.
    text = re.sub(r'<a\s+href="[^"]*"\s*>(.*?)</a>', r"[\1](#)", text, flags=re.S)
    text = re.sub(r"</?[a-zA-Z][^>]*>", "", text)
    # Links first: capture before escaping mangles the brackets.
    links: list[str] = []
    def stash_link(m: re.Match) -> str:
        links.append(m.group(1))
        return f"\x00{len(links) - 1}\x00"
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", stash_link, text)

    codes: list[str] = []
    def stash_code(m: re.Match) -> str:
        codes.append(m.group(1))
        return f"\x01{len(codes) - 1}\x01"
    text = re.sub(r"`([^`]+)`", stash_code, text)

    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", text)

    text = re.sub(r"\x01(\d+)\x01",
                  lambda m: f'<span font_desc="{MONO} {sc(10):g}" '
                            f'bgcolor="{t["inline"]}">'
                            f' {html.escape(codes[int(m.group(1))])} </span>', text)
    text = re.sub(r"\x00(\d+)\x00",
                  lambda m: f'<span foreground="{t["link"]}">'
                            f'{html.escape(links[int(m.group(1))])}</span>', text)
    return text


def text_png(markup: str, out: Path, t: dict, width: int = WIDTH) -> None:
    sh(["magick", "-background", t["bg"], "-size", f"{sc(width):.0f}x",
        f"pango:<span font_desc='{SANS} {sc(11):g}' foreground='{t['fg']}'>"
        f"{markup}</span>", str(out)])


def blocks(md: str):
    """Split the markdown into renderable chunks."""
    lines = md.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if m := re.match(r"^(#{1,3})\s+(.*)", line):
            yield ("head", len(m.group(1)), m.group(2)); i += 1
        elif line.startswith("```"):
            body = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                body.append(lines[i]); i += 1
            i += 1
            yield ("code", 0, "\n".join(body))
        elif line.strip() == "---":
            yield ("rule", 0, ""); i += 1
        elif line.lstrip().startswith("<p align"):
            chunk = []
            while i < len(lines) and "</p>" not in lines[i]:
                chunk.append(lines[i]); i += 1
            chunk.append(lines[i] if i < len(lines) else ""); i += 1
            yield ("img", 0, "\n".join(chunk))
        elif line.startswith("<sub>"):
            chunk = []
            while i < len(lines) and "</sub>" not in lines[i]:
                chunk.append(lines[i]); i += 1
            chunk.append(lines[i] if i < len(lines) else ""); i += 1
            yield ("small", 0, " ".join(chunk))
        else:
            chunk = []
            while i < len(lines) and lines[i].strip() and not re.match(
                    r"^(#{1,3}\s|```|---$|<p align|<sub>)", lines[i]):
                chunk.append(lines[i]); i += 1
            yield ("para", 0, "\n".join(chunk))


def render(src: Path, out: Path, t: dict) -> None:
    md = src.read_text(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp())
    pieces: list[tuple[Path, int]] = []   # (png, gap above)
    n = 0

    for kind, level, body in blocks(md):
        n += 1
        png = tmp / f"{n:03d}.png"
        if kind == "head":
            size = sc({1: 20, 2: 15, 3: 12.5}[level])
            text_png(f'<span font_desc="{SANS} Bold {size:g}">{inline(body, t)}</span>',
                     png, t)
            pieces.append((png, 26 if level == 1 else 22))
            if level <= 2:                      # GitHub underlines h1 and h2
                rule = tmp / f"{n:03d}r.png"
                sh(["magick", "-size", f"{sc(WIDTH):.0f}x{SCALE}",
                    f"xc:{t['rule']}", str(rule)])
                pieces.append((rule, 8))
        elif kind == "para":
            raw_lines = body.split("\n")
            if any(l.startswith("- ") for l in raw_lines):
                out_lines = []
                for raw in raw_lines:
                    if raw.startswith("- "):
                        out_lines.append("   •  " + inline(raw[2:].rstrip(), t))
                    elif raw.startswith("  ") and out_lines:
                        out_lines.append("      " + inline(raw.strip(), t))
                    else:
                        out_lines.append(inline(raw.rstrip(), t))
                text_png("\n".join(out_lines), png, t)
            else:
                # Markdown reflows a paragraph into one run; only a line
                # ending in two spaces is a hard break.
                parts, current = [], []
                for raw in raw_lines:
                    current.append(raw.strip())
                    if raw.endswith("  "):
                        parts.append(" ".join(current)); current = []
                if current:
                    parts.append(" ".join(current))
                text_png("\n".join(inline(p, t) for p in parts), png, t)
            pieces.append((png, 14))
        elif kind == "small":
            text_png(f'<span font_desc="{SANS} {sc(8.5):g}" '
                     f'foreground="{t["muted"]}">{inline(body, t)}</span>', png, t)
            pieces.append((png, 14))
        elif kind == "code":
            inner = tmp / f"{n:03d}i.png"
            sh(["magick", "-background", t["panel"],
                f"pango:<span font_desc='{MONO} {sc(9.5):g}' "
                f"foreground='{t['fg']}'>{html.escape(body)}</span>", str(inner)])
            sh(["magick", str(inner), "-bordercolor", t["panel"],
                "-border", f"{sc(16):.0f}", "-background", t["bg"],
                "-gravity", "west", "-extent", f"{sc(WIDTH):.0f}x", str(png)])
            pieces.append((png, 14))
        elif kind == "rule":
            sh(["magick", "-size", f"{sc(WIDTH):.0f}x{SCALE}",
                f"xc:{t['rule']}", str(png)])
            pieces.append((png, 24))
        elif kind == "img":
            srcs = re.findall(r'src="([^"]+)"', body)
            widths = re.findall(r'width="(\d+)"', body)
            rendered = []
            for idx, rel in enumerate(srcs):
                asset = (ROOT / rel)
                if not asset.exists():
                    continue
                piece = tmp / f"{n:03d}_{idx}.png"
                want = int(widths[idx]) if idx < len(widths) else 0
                if asset.suffix == ".svg" and t is DARK:
                    asset = dark_svg(asset, tmp)
                sh(["magick", "-density", "288", "-background", "none",
                    str(asset), "-resize", f"{sc(want or 420):.0f}x", str(piece)])
                rendered.append(str(piece))
            if not rendered:
                continue
            if len(rendered) > 1:   # match the &nbsp; gap in the markdown
                gap = tmp / f"{n:03d}_gap.png"
                sh(["magick", "-size", f"{sc(22):.0f}x1", f"xc:{t['bg']}", str(gap)])
                spaced = [rendered[0]]
                for piece in rendered[1:]:
                    spaced += [str(gap), piece]
                rendered = spaced
            # Background and gravity must precede +append, or differing
            # card heights get padded with the rasteriser's transparency.
            sh(["magick", "-background", t["bg"], "-gravity", "north",
                *rendered, "+append",
                "-gravity", "center", "-extent", f"{sc(WIDTH):.0f}x", str(png)])
            pieces.append((png, 18))

    # Each piece is parenthesised so its leading gap applies to it alone,
    # rather than to every image already in the list.
    stack = []
    for png, gap in pieces:
        stack += ["(", str(png), "-background", t["bg"],
                  "-gravity", "northwest", "-splice", f"0x{sc(gap):.0f}", ")"]
    sh(["magick", *stack, "-background", t["bg"], "-gravity", "northwest",
        "-append", "-bordercolor", t["bg"],
        "-border", f"{sc(PAD):.0f}x{sc(PAD):.0f}",
        "-resize", f"{100 / SCALE:.0f}%", "-depth", "8", "-strip", str(out)])
    print(f"Wrote {out} ({out.stat().st_size // 1024} KB)")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    theme = DARK if args.dark else LIGHT
    suffix = "-dark" if args.dark else "-light"
    out = args.out or args.source.with_name(args.source.stem + suffix + ".png")
    render(args.source, out, theme)
    return 0


if __name__ == "__main__":
    sys.exit(main())
