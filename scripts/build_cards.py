#!/usr/bin/env python3
"""Generate the dynamic cards under cards/.

  overview.svg    headline numbers
  languages.svg   share of bytes written, not share of repositories
  activity.svg    commits over the last year, private work included

Same house style and light/dark handling as the lineage graph. Reuses the
API helpers in build_readme rather than reimplementing them.

    GITHUB_TOKEN=... python scripts/build_cards.py

The activity card needs a token with `repo` scope to count private work.
A plain GITHUB_TOKEN sees public commits only, and with no token at all it
falls back to public push events, which GitHub keeps for about 90 days.
"""

from __future__ import annotations

import sys
from collections import Counter
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_readme as gh  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CARDS = ROOT / "cards"

W = 420          # the paired cards
WIDE = 860       # full width, two paired cards plus the gap between them
PAD = 18
ROW = 23

LANG_COLOR = {
    "C": "#555555", "C++": "#f34b7d", "Zig": "#ec915c", "C#": "#178600",
    "JavaScript": "#f1e05a", "Python": "#3572A5", "TypeScript": "#3178c6",
    "GDScript": "#355570", "GLSL": "#5686a5", "CMake": "#DA3434",
    "HTML": "#e34c26", "CSS": "#663399", "Shell": "#89e051",
}
PRIVATE_COLOR = "#8b949e"
FALLBACK = "#6e7681"

STYLE = """
  .bg { fill: #ffffff; }
  .frame { fill: none; stroke: #d0d7de; }
  .h { fill: #1f2328; font-size: 13.5px; font-weight: 600; }
  .k { fill: #656d76; font-size: 11.5px; }
  .v { fill: #1f2328; font-size: 11.5px; font-weight: 600; }
  .track { fill: #eaeef2; }
  @media (prefers-color-scheme: dark) {
    .bg { fill: #0d1117; }
    .frame { stroke: #30363d; }
    .h { fill: #e6edf3; }
    .k { fill: #8b949e; }
    .v { fill: #e6edf3; }
    .track { fill: #21262d; }
  }
"""


def esc(t: object) -> str:
    return escape(str(t), quote=True)


def shell(title: str, body: str, height: int, width: int = W) -> str:
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="ui-monospace,SFMono-Regular,'
        f'Menlo,Consolas,monospace">',
        f"<style>{STYLE}</style>",
        f'<rect class="bg" width="{width}" height="{height}" rx="6"/>',
        f'<rect class="frame" x="0.5" y="0.5" width="{width - 1}" '
        f'height="{height - 1}" rx="6"/>',
        f'<text class="h" x="{PAD}" y="{PAD + 12}">{esc(title)}</text>',
        body,
        "</svg>",
    ])


def visible(username: str) -> list[dict]:
    """Non-fork repositories the profile is willing to show."""
    profile = gh.tomllib.loads(gh.PROFILE.read_text(encoding="utf-8"))
    hidden = {n.lower() for n in profile.get("exclude", [])}
    return [r for r in gh.fetch_repos(username)
            if not r["fork"] and r["name"].lower() not in hidden]


def overview_body(username: str) -> tuple[str, int]:
    rows: list[tuple[str, str]] = []
    try:
        user = gh.fetch_user(username)
        created = gh.parse_time(user["created_at"])
        rows.append(("public repositories", str(user.get("public_repos", "?"))))
        rows.append(("on GitHub since", f"{created:%b %Y}, {gh.since(created)}"))
    except Exception as error:  # noqa: BLE001
        gh.warn("overview user", error)
    try:
        repos = visible(username)
        rows.append(("stars received",
                     str(sum(r["stargazers_count"] for r in repos))))
        rows.append(("languages shipped in",
                     str(len({r["language"] for r in repos if r["language"]}))))
        newest = max(repos, key=lambda r: r["pushed_at"])
        rows.append(("last public push",
                     f"{newest['name']}, {gh.ago(gh.parse_time(newest['pushed_at']))}"))
    except Exception as error:  # noqa: BLE001
        gh.warn("overview repos", error)

    rows = rows or [("data unavailable", "API call failed")]
    body, y = [], PAD + 40
    for key, value in rows:
        body.append(f'<text class="k" x="{PAD}" y="{y}">{esc(key)}</text>')
        body.append(f'<text class="v" x="{W - PAD}" y="{y}" text-anchor="end">'
                    f'{esc(value)}</text>')
        y += ROW
    return "\n".join(body), PAD * 2 + 28 + len(rows) * ROW


def language_bytes(username: str) -> Counter:
    """Bytes per language, summed across repositories.

    GitHub reports this per repo, so it costs one request each. Counting
    repositories instead would say a one-file Python script weighs the
    same as a forty-thousand-line C engine.
    """
    totals: Counter = Counter()
    for repo in visible(username):
        try:
            for lang, size in gh.api(repo["languages_url"]).items():
                totals[lang] += size
        except Exception as error:  # noqa: BLE001
            gh.warn(f"languages for {repo['name']}", error)
    return totals


def languages_body(username: str) -> tuple[str, int]:
    totals = language_bytes(username)
    if not totals:
        return (f'<text class="k" x="{PAD}" y="{PAD + 40}">data unavailable</text>',
                PAD * 2 + 40)

    top = totals.most_common(6)
    grand = sum(totals.values())
    bar_y, bar_w, bar_h = PAD + 26, W - PAD * 2, 9

    body = [f'<rect class="track" x="{PAD}" y="{bar_y}" width="{bar_w}" '
            f'height="{bar_h}" rx="4.5"/>',
            f'<clipPath id="bar"><rect x="{PAD}" y="{bar_y}" width="{bar_w}" '
            f'height="{bar_h}" rx="4.5"/></clipPath>',
            '<g clip-path="url(#bar)">']
    x = float(PAD)
    for name, n in top:
        seg = bar_w * n / grand
        body.append(f'<rect x="{x:.2f}" y="{bar_y}" width="{seg:.2f}" '
                    f'height="{bar_h}" fill="{LANG_COLOR.get(name, FALLBACK)}"/>')
        x += seg
    body.append("</g>")

    y = bar_y + bar_h + 22
    for index, (name, n) in enumerate(top):
        col = PAD if index % 2 == 0 else PAD + bar_w / 2
        if index % 2 == 0 and index:
            y += ROW
        body.append(f'<circle cx="{col + 4:.1f}" cy="{y - 4:.1f}" r="4" '
                    f'fill="{LANG_COLOR.get(name, FALLBACK)}"/>')
        body.append(f'<text class="k" x="{col + 15:.1f}" y="{y}">{esc(name)}</text>')
        body.append(f'<text class="v" x="{col + bar_w / 2 - 12:.1f}" y="{y}" '
                    f'text-anchor="end">{100 * n / grand:.1f}%</text>')
    return "\n".join(body), bar_y + bar_h + 22 + ((len(top) + 1) // 2) * ROW


def commit_rows(username: str) -> tuple[list[tuple[str, int, bool]], str]:
    """(label, commits, is_private) plus a note naming the data source.

    Private repositories are summed into one anonymous row. The counts are
    worth showing; the names are not mine to publish.
    """
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          restrictedContributionsCount
          commitContributionsByRepository(maxRepositories: 50) {
            repository { name isPrivate }
            contributions { totalCount }
          }
        }
      }
    }
    """
    try:
        c = gh.graphql(query, login=username)["user"]["contributionsCollection"]
        public: list[tuple[str, int, bool]] = []
        private = c.get("restrictedContributionsCount", 0)
        for entry in c["commitContributionsByRepository"]:
            count = entry["contributions"]["totalCount"]
            if entry["repository"]["isPrivate"]:
                private += count
            else:
                public.append((entry["repository"]["name"], count, False))
        rows = sorted(public, key=lambda r: r[1], reverse=True)[:6]
        if private:
            rows.append(("private work", private, True))
        return sorted(rows, key=lambda r: r[1], reverse=True), "last 12 months"
    except Exception as error:  # noqa: BLE001
        gh.warn("commit contributions (needs a token with repo scope)", error)

    try:  # public push events only, roughly 90 days of history
        counts: Counter = Counter()
        for event in gh.fetch_events(username):
            if event["type"] == "PushEvent":
                counts[event["repo"]["name"].split("/")[-1]] += len(
                    event["payload"].get("commits", []))
        return ([(n, c, False) for n, c in counts.most_common(6) if c],
                "recent public pushes")
    except Exception as error:  # noqa: BLE001
        gh.warn("push events", error)
        return [], "unavailable"


def activity_body(username: str) -> tuple[str, int, str]:
    rows, note = commit_rows(username)
    peak = max((r[1] for r in rows), default=0)
    if not peak:
        return (f'<text class="k" x="{PAD}" y="{PAD + 40}">'
                f'no commit data available</text>', PAD * 2 + 40, note)

    try:
        language_of = {r["name"]: r["language"] for r in visible(username)}
    except Exception:  # noqa: BLE001
        language_of = {}

    bar_x = PAD + 150
    bar_w = WIDE - bar_x - PAD - 54

    body, y = [], PAD + 44
    for name, count, is_private in rows:
        colour = (PRIVATE_COLOR if is_private
                  else LANG_COLOR.get(language_of.get(name) or "", FALLBACK))
        width = max(2.0, bar_w * count / peak)
        fade = ' opacity="0.5"' if is_private else ""
        body.append(f'<text class="{"k" if is_private else "v"}" x="{PAD}" y="{y}">'
                    f'{esc(gh.clip(name, 20))}</text>')
        body.append(f'<rect x="{bar_x}" y="{y - 9}" width="{width:.1f}" '
                    f'height="10" rx="2" fill="{colour}"{fade}/>')
        body.append(f'<text class="k" x="{WIDE - PAD}" y="{y}" text-anchor="end">'
                    f'{count}</text>')
        y += ROW + 3
    return "\n".join(body), PAD * 2 + 32 + len(rows) * (ROW + 3), note


def main() -> int:
    profile = gh.tomllib.loads(gh.PROFILE.read_text(encoding="utf-8"))
    username = profile["username"]
    CARDS.mkdir(exist_ok=True)

    # The paired cards sit side by side, so they are rendered to a shared
    # height rather than left to jag against each other.
    ov_body, ov_h = overview_body(username)
    lg_body, lg_h = languages_body(username)
    pair_h = max(ov_h, lg_h)
    act_body, act_h, note = activity_body(username)

    for name, svg in (
        ("overview", shell("Overview", ov_body, pair_h)),
        ("languages", shell("Languages by bytes written", lg_body, pair_h)),
        ("activity", shell(f"Commits, {note}", act_body, act_h, WIDE)),
    ):
        path = CARDS / f"{name}.svg"
        path.write_text(svg, encoding="utf-8")
        print(f"  {path.relative_to(ROOT)} ({len(svg)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
