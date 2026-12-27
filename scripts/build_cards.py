#!/usr/bin/env python3
"""Generate the dynamic cards under cards/.

  overview.svg    headline numbers
  languages.svg   share of bytes written, not share of repositories
  activity.svg    commits over the last year, private work included

Same house style and light/dark handling as the lineage graph. Reuses the
API helpers in build_readme rather than reimplementing them.

    GITHUB_TOKEN=... python scripts/build_cards.py

Public commit counts come from REST and work with the GITHUB_TOKEN that
Actions provides automatically. The single aggregate row for private work
needs two extra things, and the card says so on its face when they are
missing:

  1. Settings > Public profile > "Include private contributions on my
     profile", which publishes the count anonymously.
  2. Any classic PAT, stored as the READ_USER_TOKEN secret. It needs NO
     scopes at all. The repository-scoped token Actions injects cannot
     read user contribution data, which is the only reason a PAT is
     involved; it is not being used to read private repositories.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from datetime import timedelta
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


def commit_count(full_name: str, username: str, since: str) -> int:
    """Commits authored by `username` in one repo since `since`.

    Asking for a single commit per page makes the Link header's last page
    number the total count, so this is one request per repository instead
    of paging through every commit.
    """
    url = (f"https://api.github.com/repos/{full_name}/commits"
           f"?author={username}&since={since}&per_page=1")
    request = gh.urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "profile-readme-builder", **gh._auth()})
    with gh.urllib.request.urlopen(request, timeout=15) as response:
        link = response.headers.get("Link", "")
        page = gh.json.load(response)
    if not page:
        return 0
    found = re.search(r'[?&]page=(\d+)>;\s*rel="last"', link)
    return int(found.group(1)) if found else 1


def private_total(username: str) -> int | None:
    """Aggregate private commit count, or None if it is not readable.

    Needs two things: the account setting that publishes private
    contribution counts anonymously, and any authenticated token. The
    Actions GITHUB_TOKEN is not enough, because a repository-scoped
    installation token cannot read user contribution data.
    """
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection { restrictedContributionsCount }
      }
    }
    """
    try:
        data = gh.graphql(query, login=username)
        return data["user"]["contributionsCollection"]["restrictedContributionsCount"]
    except Exception as error:  # noqa: BLE001
        gh.warn("private contribution count", error)
        return None


def commit_rows(username: str) -> tuple[list[tuple[str, int, bool]], str, bool]:
    """(label, commits, is_private) rows, a period note, and whether the
    private aggregate was available.

    Public counts come from REST, which the plain GITHUB_TOKEN can read.
    Private work is one anonymous row: the volume is worth showing, the
    repository names are not.
    """
    since = (gh.NOW - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows: list[tuple[str, int, bool]] = []
    try:
        for repo in visible(username):
            try:
                count = commit_count(repo["full_name"], username, since)
            except Exception as error:  # noqa: BLE001
                gh.warn(f"commits for {repo['name']}", error)
                continue
            if count:
                rows.append((repo["name"], count, False))
    except Exception as error:  # noqa: BLE001
        gh.warn("repository list", error)

    rows.sort(key=lambda r: r[1], reverse=True)
    rows = rows[:6]

    private = private_total(username)
    if private:
        rows.append(("private work", private, True))
        rows.sort(key=lambda r: r[1], reverse=True)
    return rows, "last 12 months", private is not None


def activity_body(username: str) -> tuple[str, int, str]:
    rows, note, private_ok = commit_rows(username)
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

    height = PAD * 2 + 32 + len(rows) * (ROW + 3)
    if not private_ok:
        body.append(f'<text class="k" x="{PAD}" y="{y + 4}" opacity="0.75">'
                    f'public repositories only, private work not counted</text>')
        height += ROW
    return "\n".join(body), height, note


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
