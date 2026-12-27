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
import zlib
from collections import Counter
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_readme as gh  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CARDS = ROOT / "cards"

# 400 each, so two side by side plus the space between them come to ~804
# and fit the readme column. At 420 they totalled ~865 and GitHub wrapped
# the second onto its own line. Kept as two images on purpose: stacking on
# a phone is correct, and one merged wide image would scale to ~45% there
# and take the text with it.
W = 400          # the paired cards
WIDE = 860       # full width, two paired cards plus the gap between them
PAD = 18
ROW = 23

LANG_COLOR = {
    "C": "#555555", "C++": "#f34b7d", "Zig": "#ec915c", "C#": "#178600",
    "JavaScript": "#f1e05a", "Python": "#3572A5", "TypeScript": "#3178c6",
    "GDScript": "#355570", "GLSL": "#5686a5", "CMake": "#DA3434",
    "HTML": "#e34c26", "CSS": "#663399", "Shell": "#89e051",
}
FALLBACK = "#6e7681"

# The timeline colours by project, not by language: four of these repos are
# C and would otherwise stack as one indistinguishable grey block.
#
# A project's hue comes from its position in the repository list ordered by
# creation date, stepped by the golden angle. That matters for three
# reasons. It is stable, so a project keeps its colour forever instead of
# swapping every time the commit ranking shifts. It needs no maintenance,
# because a new repository is always the newest and simply takes the next
# hue without disturbing the others. And the golden angle guarantees
# successive hues land far apart, which a hash of the name would not.
GOLDEN_ANGLE = 137.508


def hue_for(index: int) -> str:
    """Mid-tone colour for a creation-order index, legible on both canvases."""
    return f"hsl({(index * GOLDEN_ANGLE) % 360:.1f}, 58%, 55%)"

STYLE = """
  .bg { fill: #ffffff; }
  .frame { fill: none; stroke: #d0d7de; }
  .h { fill: #1f2328; font-size: 13.5px; font-weight: 600; }
  .k { fill: #656d76; font-size: 11.5px; }
  .v { fill: #1f2328; font-size: 11.5px; font-weight: 600; }
  .track { fill: #eaeef2; }
  .hbg { fill: #d8dee4; }
  .hfg { fill: #8c959f; }
  @media (prefers-color-scheme: dark) {
    .bg { fill: #0d1117; }
    .frame { stroke: #30363d; }
    .h { fill: #e6edf3; }
    .k { fill: #8b949e; }
    .v { fill: #e6edf3; }
    .track { fill: #21262d; }
    .hbg { fill: #272e38; }
    .hfg { fill: #6e7681; }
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
        (f'<text class="h" x="{PAD}" y="{PAD + 12}">{esc(title)}</text>'
         if title else ""),
        body,
        "</svg>",
    ])


def series_colors(username: str) -> dict[str, str]:
    """Permanent colour per repository, keyed to creation order."""
    try:
        oldest_first = sorted(visible(username), key=lambda r: r["created_at"])
    except Exception as error:  # noqa: BLE001
        gh.warn("colour assignment", error)
        return {}
    return {repo["name"]: hue_for(i) for i, repo in enumerate(oldest_first)}


def colour_for(label: str, owned: dict[str, str]) -> str:
    """Colour for any series, including repositories I do not own.

    Creation order is unknowable for someone else's repository, so those
    hash their full name into the space past mine. Stable forever, and
    still golden-angle spaced.
    """
    if label in owned:
        return owned[label]
    offset = zlib.crc32(label.encode()) % 97
    return hue_for(len(owned) + offset)


def visible(username: str) -> list[dict]:
    """Non-fork repositories the profile is willing to show."""
    profile = gh.tomllib.loads(gh.PROFILE.read_text(encoding="utf-8"))
    hidden = {n.lower() for n in profile.get("exclude", [])}
    hidden.add(username.lower())   # the profile repo counting itself is noise
    return [r for r in gh.fetch_repos(username)
            if not r["fork"] and r["name"].lower() not in hidden]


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
        newest = max(repos, key=lambda r: r["pushed_at"])
        # Days, not hours: an hour-resolution row rewrites this card every
        # time the workflow wakes up, for no new information.
        rows.append(("last public push",
                     f"{newest['name']}, "
                     f"{gh.ago_days(gh.parse_time(newest['pushed_at']))}"))
    except Exception as error:  # noqa: BLE001
        gh.warn("overview repos", error)

    totals = language_bytes(username)
    if totals:
        rows.append(("languages used", str(len(totals))))

    rows = rows or [("data unavailable", "API call failed")]
    body, y = [], PAD + 40
    for key, value in rows:
        body.append(f'<text class="k" x="{PAD}" y="{y}">{esc(key)}</text>')
        body.append(f'<text class="v" x="{W - PAD}" y="{y}" text-anchor="end">'
                    f'{esc(value)}</text>')
        y += ROW
    return "\n".join(body), PAD * 2 + 28 + len(rows) * ROW


def languages_body(username: str) -> tuple[str, int]:
    totals = language_bytes(username)
    if not totals:
        return (f'<text class="k" x="{PAD}" y="{PAD + 40}">data unavailable</text>',
                PAD * 2 + 40)

    # Top six get a slice and a label; the rest become one honest remainder
    # so the bar adds up to the whole instead of trailing off into track.
    top = totals.most_common(6)
    grand = sum(totals.values())
    rest = grand - sum(n for _, n in top)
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
    if rest:
        body.append(f'<rect x="{x:.2f}" y="{bar_y}" width="{bar_w - (x - PAD):.2f}" '
                    f'height="{bar_h}" fill="{FALLBACK}"/>')
    body.append("</g>")

    legend = top + ([(f"{len(totals) - 6} more", rest)] if rest else [])
    y = bar_y + bar_h + 22
    for index, (name, n) in enumerate(legend):
        col = PAD if index % 2 == 0 else PAD + bar_w / 2
        if index % 2 == 0 and index:
            y += ROW
        fill = FALLBACK if name.endswith("more") else LANG_COLOR.get(name, FALLBACK)
        body.append(f'<circle cx="{col + 4:.1f}" cy="{y - 4:.1f}" r="4" '
                    f'fill="{fill}"/>')
        body.append(f'<text class="k" x="{col + 15:.1f}" y="{y}">{esc(name)}</text>')
        body.append(f'<text class="v" x="{col + bar_w / 2 - 12:.1f}" y="{y}" '
                    f'text-anchor="end">{100 * n / grand:.1f}%</text>')
    return "\n".join(body), bar_y + bar_h + 22 + ((len(legend) + 1) // 2) * ROW


def commit_dates(full_name: str, username: str, since: str) -> list:
    """Dates of commits authored by `username` in one repo since `since`.

    A full page gives both the count and the timing for the price of the
    one request the bare count used to cost. None of these repos has more
    than a hundred commits in a year, but the Link header is followed
    anyway so that stops being an assumption.
    """
    dates, url = [], (f"https://api.github.com/repos/{full_name}/commits"
                      f"?author={username}&since={since}&per_page=100")
    while url:
        request = gh.urllib.request.Request(url, headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "profile-readme-builder", **gh._auth()})
        with gh.urllib.request.urlopen(request, timeout=20) as response:
            link = response.headers.get("Link", "")
            page = gh.json.load(response)
        dates += [gh.parse_time(c["commit"]["author"]["date"]) for c in page]
        nxt = re.search(r'<([^>]+)>;\s*rel="next"', link)
        url = nxt.group(1) if nxt else None
    return dates


WEEKS = 52


def week_start(moment: datetime) -> datetime:
    """Monday 00:00 UTC of the week `moment` falls in."""
    midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight - timedelta(days=midnight.weekday())


# The window is anchored to a Monday rather than to the current instant.
# Measuring back from `now` meant the bucket edges slid by an hour every
# hour, so commits crossed between weeks and all 52 bars were redrawn on
# every run: 228 changed lines for a chart nobody could tell apart. Real
# calendar weeks hold still until either a week turns over or a commit
# lands, which are the only two things the chart is trying to show.
THIS_WEEK = week_start(gh.NOW)
WINDOW_START = THIS_WEEK - timedelta(days=(WEEKS - 1) * 7)


def hidden_names(username: str) -> set[str]:
    profile = gh.tomllib.loads(gh.PROFILE.read_text(encoding="utf-8"))
    return {n.lower() for n in profile.get("exclude", [])} | {username.lower()}


def bucket(series: dict, label: str, when, count: int) -> None:
    """Add `count` commits to the week `when` falls in, oldest week first."""
    index = (THIS_WEEK - week_start(when)).days // 7
    if 0 <= index < WEEKS:
        series.setdefault(label, [0] * WEEKS)[WEEKS - 1 - index] += count


def weekly_from_graphql(username: str) -> tuple[dict, int, list[str]]:
    """Every repository committed to, owned or not, from one request.

    This is the complete picture: repositories belonging to other people
    are included, which the REST path cannot see, and daily buckets come
    back ready to fold into weeks. Private repositories are summed into
    one anonymous band whether the token can name them or not.
    """
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          restrictedContributionsCount
          commitContributionsByRepository(maxRepositories: 100) {
            repository { nameWithOwner isPrivate }
            contributions(first: 100) {
              pageInfo { hasNextPage }
              nodes { occurredAt commitCount }
            }
          }
        }
      }
    }
    """
    collection = gh.graphql(query, login=username)["user"]["contributionsCollection"]
    hidden, notes = hidden_names(username), []
    series: dict[str, list[int]] = {}
    private = collection.get("restrictedContributionsCount", 0)

    for entry in collection["commitContributionsByRepository"]:
        owner, _, name = entry["repository"]["nameWithOwner"].partition("/")
        days = entry["contributions"]
        if entry["repository"]["isPrivate"]:
            # Counted, never named, regardless of what the token can see.
            private += sum(d["commitCount"] for d in days["nodes"])
            continue
        if name.lower() in hidden:
            continue
        # hasNextPage, not a count comparison: totalCount on this connection
        # counts commits while nodes are days, so comparing them fired for
        # every repository where two commits ever landed on one day.
        if days["pageInfo"]["hasNextPage"]:
            notes.append(f"{name} truncated at {len(days['nodes'])} days")
        # Someone else's repository keeps its owner prefix so it cannot be
        # mistaken for one of mine.
        label = name if owner.lower() == username.lower() else f"{owner}/{name}"
        for day in days["nodes"]:
            bucket(series, label, gh.parse_time(day["occurredAt"]), day["commitCount"])
    return series, private, notes


def weekly_from_rest(username: str) -> dict:
    """Fallback: public repositories I own. No external work, no private."""
    since = WINDOW_START.strftime("%Y-%m-%dT%H:%M:%SZ")
    series: dict[str, list[int]] = {}
    try:
        repos = visible(username)
    except Exception as error:  # noqa: BLE001
        gh.warn("repository list", error)
        return series

    for repo in repos:
        # pushed_at older than the window means no commits inside it, so
        # there is nothing to ask for.
        if repo["pushed_at"] < since:
            continue
        try:
            for when in commit_dates(repo["full_name"], username, since):
                bucket(series, repo["name"], when, 1)
        except Exception as error:  # noqa: BLE001
            gh.warn(f"commits for {repo['name']}", error)
    return series


def weekly_commits(username: str) -> tuple[dict, int | None, list[str]]:
    """({label: [52 weekly counts]}, private total or None, warnings)."""
    try:
        series, private, notes = weekly_from_graphql(username)
        if series or private:
            return series, private, notes
        gh.warn("contribution API", RuntimeError("returned nothing"))
    except Exception as error:  # noqa: BLE001
        gh.warn("contribution API (needs a token)", error)
    return (weekly_from_rest(username), None,
            ["external and private work not counted"])


# Private work is drawn as a hatched band rather than a solid one. Its
# total is real but its timing is invented by spread(), so the texture is
# what keeps the chart honest: a solid band would look measured.
HATCH = """
<pattern id="hatch" width="5" height="5" patternUnits="userSpaceOnUse"
         patternTransform="rotate(45)">
  <rect width="5" height="5" class="hbg"/>
  <rect width="2" height="5" class="hfg"/>
</pattern>
"""


def spread(total: int, columns: int) -> list[int]:
    """Distribute `total` across `columns` as evenly as whole units allow.

    Cumulative rounding, so the fractional part carries forward instead of
    being dropped per column, and the running sum lands exactly on `total`
    at the last column. Spreading 5 over 3 gives 2, 1, 2.
    """
    out, previous = [], 0
    for index in range(1, columns + 1):
        running = round(total * index / columns)
        out.append(running - previous)
        previous = running
    return out


def activity_body(username: str) -> tuple[str, int, str]:
    series, private, notes = weekly_commits(username)
    if not series:
        return (f'<text class="k" x="{PAD}" y="{PAD + 40}">'
                f'no commit data available</text>', PAD * 2 + 40, "last 12 months")

    totals = {name: sum(weeks) for name, weeks in series.items()}
    ranked = sorted(totals, key=lambda n: totals[n], reverse=True)

    # A project earns its own band by holding a real share of the year,
    # not by placing in an arbitrary top N. The tail is still real work
    # and stays on the chart, just pooled.
    settings = gh.tomllib.loads(gh.PROFILE.read_text(encoding="utf-8")).get("activity", {})
    share = settings.get("major_share", 0.08)
    cap = settings.get("max_series", 6)
    grand = sum(totals.values()) or 1
    named = [n for n in ranked if totals[n] / grand >= share][:cap]
    tail = [n for n in ranked if n not in named]
    if tail:
        series["other"] = [sum(series[n][w] for n in tail) for w in range(WEEKS)]
        totals["other"] = sum(totals[n] for n in tail)
    order = named + (["other"] if tail else [])
    owned = series_colors(username)
    colour = {name: colour_for(name, owned) for name in series}
    colour["other"] = FALLBACK

    # The private total is known, its distribution is not, so it is spread
    # flat and sits at the bottom of every column as a hatched floor.
    if private:
        series["private work"] = spread(private, WEEKS)
        totals["private work"] = private
        colour["private work"] = "url(#hatch)"
        order = ["private work"] + order

    chart_h, top = 96, PAD + 34
    slot = (WIDE - PAD * 2) / WEEKS
    bar_w = slot - 2.4
    tallest = max(sum(series[n][w] for n in order) for w in range(WEEKS)) or 1

    body = [f"<defs>{HATCH}</defs>"]
    for week in range(WEEKS):
        y = top + chart_h
        x = PAD + week * slot
        for name in order:
            count = series[name][week]
            if not count:
                continue
            height = count / tallest * chart_h
            y -= height
            body.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" '
                        f'height="{height:.1f}" fill="{colour[name]}"/>')

    baseline = top + chart_h
    body.append(f'<rect class="track" x="{PAD}" y="{baseline}" '
                f'width="{WIDE - PAD * 2}" height="1"/>')

    # Month ticks, derived from the same week edges the buckets used.
    for week in range(WEEKS):
        when = THIS_WEEK - timedelta(days=(WEEKS - 1 - week) * 7)
        previous = THIS_WEEK - timedelta(days=(WEEKS - week) * 7)
        if when.month != previous.month and week:
            body.append(f'<text class="k" x="{PAD + week * slot:.1f}" '
                        f'y="{baseline + 15}" font-size="9.5">'
                        f'{when:%b}</text>')

    legend_y = baseline + 36
    # `order` already carries the private band, so it must not be appended
    # a second time; it only needs flagging so it draws its hatch swatch.
    entries = [(n, totals[n], n == "private work") for n in order]
    entries.sort(key=lambda e: e[1], reverse=True)

    column = (WIDE - PAD * 2) / 4
    for index, (name, count, is_private) in enumerate(entries):
        x = PAD + (index % 4) * column
        y = legend_y + (index // 4) * ROW
        fill = "url(#hatch)" if is_private else colour.get(name, FALLBACK)
        body.append(f'<rect x="{x:.1f}" y="{y - 8:.1f}" width="9" '
                    f'height="9" rx="2" fill="{fill}"/>')
        body.append(f'<text class="k" x="{x + 15:.1f}" y="{y:.1f}">'
                    f'{esc(gh.clip(name, 15))}</text>')
        body.append(f'<text class="v" x="{x + column - 14:.1f}" y="{y:.1f}" '
                    f'text-anchor="end">{count}</text>')

    rows = (len(entries) + 3) // 4
    height = legend_y + rows * ROW + 6

    # Say plainly what the chart does and does not know. A silently
    # incomplete chart is worse than one that admits its gaps.
    footnotes = list(notes)
    if private:
        footnotes.insert(0, "private work is spread evenly: the total is "
                            "published, the timing is not")
    for line in footnotes:
        body.append(f'<text class="k" x="{PAD}" y="{height + 4}" '
                    f'opacity="0.75">{esc(line)}</text>')
        height += ROW
    return "\n".join(body), height + PAD - 6, "last 12 months"


def main() -> int:
    profile = gh.tomllib.loads(gh.PROFILE.read_text(encoding="utf-8"))
    username = profile["username"]
    CARDS.mkdir(exist_ok=True)

    # Side by side, so they share a height rather than jagging against
    # each other when one has more rows than the other.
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
