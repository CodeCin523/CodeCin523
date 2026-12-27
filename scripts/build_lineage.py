#!/usr/bin/env python3
"""Draw the project lineage in data/profile.toml as an SVG.

Standard library only, and no network: the whole graph comes from the
[lineage] table. Rows are declared by hand because a real layout solver
would be overkill for a dozen nodes and would reflow the picture every
time a node is added.

    python scripts/build_lineage.py            # writes lineage.svg
    python scripts/build_lineage.py --out x.svg
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / "data" / "profile.toml"
OUTPUT = ROOT / "lineage.svg"

NODE_W, NODE_H = 210, 52
GAP_X, GAP_Y = 26, 42
MARGIN = 22
HEADER = 34

# GitHub's own language colours, so the graph matches the repo list.
LANG_COLOR = {
    "C": "#555555",
    "C++": "#f34b7d",
    "Zig": "#ec915c",
    "C#": "#178600",
    "JavaScript": "#f1e05a",
    "Python": "#3572A5",
}


def esc(text: str) -> str:
    return escape(str(text), quote=True)


def fit(text: str, pixels: float, font_px: float) -> str:
    """Clip text to a pixel budget. Monospace, so 0.6em per character."""
    limit = int(pixels / (font_px * 0.6))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def layout(nodes: list[dict]) -> tuple[dict[str, tuple[float, float]], int, int]:
    """Place nodes row by row, each row centred on the widest row."""
    rows: dict[int, list[dict]] = {}
    for node in nodes:
        rows.setdefault(int(node.get("row", 0)), []).append(node)

    widest = max(len(r) for r in rows.values())
    width = MARGIN * 2 + widest * NODE_W + (widest - 1) * GAP_X
    # Extra 18px at the bottom so the legend has a line of its own.
    height = HEADER + MARGIN * 2 + 18 + len(rows) * NODE_H + (len(rows) - 1) * GAP_Y

    centers: dict[str, tuple[float, float]] = {}
    for index, key in enumerate(sorted(rows)):
        row = rows[key]
        span = len(row) * NODE_W + (len(row) - 1) * GAP_X
        x = (width - span) / 2
        y = HEADER + MARGIN + index * (NODE_H + GAP_Y)
        for node in row:
            centers[node["id"]] = (x + NODE_W / 2, y + NODE_H / 2)
            x += NODE_W + GAP_X
    return centers, width, height


def edge_path(start: tuple[float, float], end: tuple[float, float]) -> str:
    """Bezier between two nodes.

    Siblings on the same row connect edge to edge horizontally; a vertical
    curve between them would double back on itself and read as a smear.
    """
    if abs(start[1] - end[1]) < 1:
        left, right = sorted((start, end), key=lambda p: p[0])
        forward = start[0] < end[0]
        x1 = (left[0] + NODE_W / 2) if forward else (right[0] - NODE_W / 2)
        x2 = (right[0] - NODE_W / 2) if forward else (left[0] + NODE_W / 2)
        return f"M{x1:.1f},{start[1]:.1f} L{x2:.1f},{end[1]:.1f}"

    x1, y1 = start[0], start[1] + NODE_H / 2
    x2, y2 = end[0], end[1] - NODE_H / 2
    midpoint = (y1 + y2) / 2
    return f"M{x1:.1f},{y1:.1f} C{x1:.1f},{midpoint:.1f} {x2:.1f},{midpoint:.1f} {x2:.1f},{y2:.1f}"


def render(profile: dict, username: str) -> str:
    lineage = profile.get("lineage", {})
    nodes = lineage.get("node", [])
    if not nodes:
        raise SystemExit("No [[lineage.node]] entries in profile.toml")

    centers, width, height = layout(nodes)
    by_id = {node["id"]: node for node in nodes}

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="ui-monospace,SFMono-Regular,'
        f'Menlo,Consolas,monospace">',
        "<style>",
        "  .bg { fill: #ffffff; }",
        "  .frame { fill: none; stroke: #d0d7de; }",
        "  .title { fill: #1f2328; font-size: 13px; font-weight: 600; }",
        "  .sub { fill: #656d76; font-size: 10.5px; }",
        "  .box { fill: #f6f8fa; stroke: #d0d7de; }",
        "  .box-dim { fill: #f6f8fa; stroke: #d0d7de; stroke-dasharray: 4 3; }",
        "  .name { fill: #1f2328; font-size: 12.5px; font-weight: 600; }",
        "  .name-dim { fill: #656d76; font-size: 12.5px; font-weight: 600; }",
        "  .note { fill: #656d76; font-size: 9.5px; }",
        "  .year { fill: #8c959f; font-size: 9.5px; }",
        "  .edge { fill: none; stroke: #afb8c1; stroke-width: 1.6; }",
        "  .arrow { fill: #afb8c1; }",
        "  @media (prefers-color-scheme: dark) {",
        "    .bg { fill: #0d1117; }",
        "    .frame { stroke: #30363d; }",
        "    .title { fill: #e6edf3; }",
        "    .sub, .note { fill: #8b949e; }",
        "    .box, .box-dim { fill: #161b22; stroke: #30363d; }",
        "    .name { fill: #e6edf3; }",
        "    .name-dim { fill: #8b949e; }",
        "    .year { fill: #6e7681; }",
        "    .edge { stroke: #484f58; }",
        "    .arrow { fill: #484f58; }",
        "  }",
        "</style>",
        '<defs><marker id="tip" viewBox="0 0 9 9" refX="8" refY="4.5" '
        'markerWidth="5" markerHeight="5" orient="auto-start-reverse">'
        '<path class="arrow" d="M0.5,0.5 L8.5,4.5 L0.5,8.5 z"/></marker></defs>',
        f'<rect class="bg" width="{width}" height="{height}" rx="6"/>',
        f'<rect class="frame" x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="6"/>',
        f'<text class="title" x="{MARGIN}" y="22">two lost school projects, and everything they turned into</text>',
    ]

    for source, target in lineage.get("edges", []):
        if source in centers and target in centers:
            parts.append(
                f'<path class="edge" marker-end="url(#tip)" '
                f'd="{edge_path(centers[source], centers[target])}"/>'
            )
        else:
            print(f"  ! edge references unknown node: {source} -> {target}",
                  file=sys.stderr)

    for node in nodes:
        cx, cy = centers[node["id"]]
        x, y = cx - NODE_W / 2, cy - NODE_H / 2
        dim = node.get("status") in ("private", "lost")
        accent = LANG_COLOR.get(node.get("lang", ""), "#8b949e")

        group = []
        group.append(
            f'<rect class="{"box-dim" if dim else "box"}" x="{x:.1f}" y="{y:.1f}" '
            f'width="{NODE_W}" height="{NODE_H}" rx="6"/>'
        )
        # Language stripe down the left edge, muted for unpublished work.
        group.append(
            f'<rect x="{x:.1f}" y="{y + 1:.1f}" width="3.5" height="{NODE_H - 2}" '
            f'rx="2" fill="{accent}" opacity="{0.45 if dim else 1}"/>'
        )
        inner = NODE_W - 26
        group.append(
            f'<text class="{"name-dim" if dim else "name"}" x="{x + 13:.1f}" '
            f'y="{y + 21:.1f}">{esc(fit(node["label"], inner - 34, 12.5))}</text>'
        )
        group.append(
            f'<text class="year" x="{x + NODE_W - 13:.1f}" y="{y + 21:.1f}" '
            f'text-anchor="end">{esc(node.get("year", ""))}</text>'
        )
        group.append(
            f'<text class="note" x="{x + 13:.1f}" y="{y + 38:.1f}">'
            f'{esc(fit(node.get("note", ""), inner, 9.5))}</text>'
        )

        body = "".join(group)
        repo = node.get("repo")
        if repo and node.get("status") == "public":
            url = f"https://github.com/{username}/{repo}"
            parts.append(f'<a href="{esc(url)}" target="_blank">{body}</a>')
        else:
            parts.append(body)

    parts.append(
        f'<text class="sub" x="{MARGIN}" y="{height - 9}">'
        f"solid = public, dashed = unpublished or lost</text>"
    )
    parts.append("</svg>")
    return "\n".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    args = parser.parse_args()

    profile = tomllib.loads(PROFILE.read_text(encoding="utf-8"))
    svg = render(profile, profile["username"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(svg, encoding="utf-8")
    print(f"Wrote {args.out.relative_to(ROOT)} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
