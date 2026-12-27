#!/usr/bin/env python3
"""Render README.md from a template, data/profile.toml and the GitHub API.

Standard library only, so CI needs no pip install. Every network call is
optional: if one fails the section degrades to something sensible rather
than taking the whole build down with it.

    GITHUB_TOKEN=... python scripts/build_readme.py
    python scripts/build_readme.py --preview    # render every variant

Fetches are cached per process, so --preview costs the same API budget
as a single build.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROFILE = ROOT / "data" / "profile.toml"
OUTPUT = ROOT / "README.md"
VARIANTS = ROOT / "variants"
PREVIEWS = ROOT / "previews"

PANEL_WIDTH = 68
SPARK = "▁▂▃▄▅▆▇█"
NOW = datetime.now(timezone.utc)
# Nothing rendered into a committed file may depend on the minute hand.
# Anything that does produces a fresh diff on every scheduled run, so the
# workflow commits a visually identical page forever. Day resolution is as
# fine as anything on these cards actually reads.
TODAY = NOW.replace(hour=0, minute=0, second=0, microsecond=0)

# The generated-at stamp, in the one format render() writes it in. Used both
# to refresh it and to ignore it when deciding whether a page really changed.
STAMP_RE = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d UTC")


# --------------------------------------------------------------------- api


def api(url: str) -> object:
    """GET a GitHub REST URL and decode the JSON body."""
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "profile-readme-builder",
            **_auth(),
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)


def graphql(query: str, **variables: object) -> object:
    """POST a GraphQL query. Raises if the API reports errors."""
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "profile-readme-builder",
            **_auth(),
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        body = json.load(response)
    if "errors" in body:
        raise RuntimeError(body["errors"][0].get("message", "graphql error"))
    return body["data"]


def _auth() -> dict[str, str]:
    token = os.environ.get("GITHUB_TOKEN", "")
    return {"Authorization": f"Bearer {token}"} if token else {}


def warn(section: str, error: Exception) -> None:
    print(f"  ! {section}: {type(error).__name__}: {error}", file=sys.stderr)


# ------------------------------------------------------------------ layout


def width(text: str) -> int:
    """Display width, counting CJK and emoji cells as two columns."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def clip(text: str, limit: int) -> str:
    """Truncate to `limit` display columns, with an ellipsis if cut."""
    if width(text) <= limit:
        return text
    out = ""
    for char in text:
        if width(out) + width(char) > limit - 1:
            break
        out += char
    return out + "…"


def row(text: str = "") -> str:
    """One panel line, padded so the right border stays flush."""
    text = clip(text, PANEL_WIDTH - 4)
    return f"│ {text}{' ' * (PANEL_WIDTH - 4 - width(text))} │"


def sparkline(counts: list[int]) -> str:
    if not counts or max(counts) == 0:
        return SPARK[0] * len(counts)
    peak = max(counts)
    return "".join(SPARK[round(c / peak * (len(SPARK) - 1))] for c in counts)


def since(start: datetime) -> str:
    """Coarse human duration: '2y 3m', '5m 12d', '9d'."""
    years, rest = divmod((NOW - start).days, 365)
    months = min(rest // 30, 11)  # 364 days would otherwise read as "12m"
    parts = [(years, "y"), (months, "m"), (rest - months * 30, "d")]
    kept = [f"{value}{unit}" for value, unit in parts if value]
    return " ".join(kept[:2]) or "today"


def ago(moment: datetime) -> str:
    seconds = (NOW - moment).total_seconds()
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{int(seconds // size)}{unit} ago"
    return "just now"


def ago_days(moment: datetime) -> str:
    """Same idea at day resolution, for anything that gets committed.

    `ago` reads in hours and so changes between two runs that have nothing
    new to report. This one only moves when the date does.
    """
    midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    days = max((TODAY - midnight).days, 0)
    return {0: "today", 1: "yesterday"}.get(days, f"{days}d ago")


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# -------------------------------------------------------------- data fetch

_CACHE: dict[str, object] = {}


def fetch_user(username: str) -> dict:
    if "user" not in _CACHE:
        _CACHE["user"] = api(f"https://api.github.com/users/{username}")
    return _CACHE["user"]


def fetch_repos(username: str) -> list[dict]:
    if "repos" not in _CACHE:
        _CACHE["repos"] = api(
            f"https://api.github.com/users/{username}/repos?per_page=100&sort=pushed"
        )
    return _CACHE["repos"]


def fetch_events(username: str) -> list[dict]:
    """Public events, newest first (several sections read them)."""
    if "events" not in _CACHE:
        events: list[dict] = []
        for page in range(1, 4):
            batch = api(
                f"https://api.github.com/users/{username}/events/public"
                f"?per_page=100&page={page}"
            )
            events.extend(batch)
            if len(batch) < 100:
                break
        _CACHE["events"] = events
    return _CACHE["events"]


def fetch_activity(username: str) -> tuple[str, str] | None:
    """Return (sparkline, caption) from the contribution graph, or None.

    The GraphQL contribution calendar needs a token with read:user, which
    the default GITHUB_TOKEN does not have. When it is unavailable we
    derive a 12-week shape from public push events instead. None means
    neither source had anything to say, so the caller omits the row
    rather than publishing an empty graph.
    """
    if "activity" in _CACHE:
        return _CACHE["activity"]

    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            totalContributions
            weeks { contributionDays { date contributionCount } }
          }
        }
      }
    }
    """
    result: tuple[str, str] | None = None
    try:
        calendar = graphql(query, login=username)["user"]["contributionsCollection"][
            "contributionCalendar"
        ]
        months: Counter[str] = Counter()
        for week in calendar["weeks"]:
            for day in week["contributionDays"]:
                months[day["date"][:7]] += day["contributionCount"]
        shape = [months[key] for key in sorted(months)][-12:]
        total = calendar["totalContributions"]
        result = sparkline(shape), f"{total} contributions, last 12 months"
    except Exception as error:  # noqa: BLE001, any failure falls back
        warn("contribution graph (add a READ_USER_TOKEN secret)", error)

    if result is None:
        try:
            weeks: Counter[int] = Counter()
            commits = 0
            for event in fetch_events(username):
                if event["type"] != "PushEvent":
                    continue
                age_weeks = (NOW - parse_time(event["created_at"])).days // 7
                if age_weeks < 12:
                    size = len(event["payload"].get("commits", []))
                    weeks[age_weeks] += size
                    commits += size
            if commits:
                shape = [weeks[i] for i in range(11, -1, -1)]
                result = sparkline(shape), f"{commits} commits pushed, last 12 weeks"
            else:
                print(
                    "  ! no recent public pushes, omitting activity row",
                    file=sys.stderr,
                )
        except Exception as error:  # noqa: BLE001
            warn("push activity", error)

    _CACHE["activity"] = result
    return result


def fetch_pushes(username: str, limit: int = 4) -> list[tuple[str, str, str]]:
    """Most recent distinct commits as (message, repo, relative time)."""
    out: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for event in fetch_events(username):
        if event["type"] != "PushEvent":
            continue
        repo = event["repo"]["name"].split("/")[-1]
        when = ago(parse_time(event["created_at"]))
        for commit in reversed(event["payload"].get("commits", [])):
            message = commit["message"].splitlines()[0].strip()
            if message.startswith("Merge ") or message in seen:
                continue
            seen.add(message)
            out.append((message, repo, when))
            if len(out) == limit:
                return out
    return out


# ----------------------------------------------------------------- sections


def build_panel(profile: dict, username: str) -> str:
    rows: list[str] = [row()]

    labels = {
        "shipping": "shipping",
        "building": "building",
        "reading": "reading",
        "learning": "learning",
    }
    for key, label in labels.items():
        value = profile.get("now", {}).get(key)
        if value:
            rows.append(row(f"▸ {label:<10} {value}"))

    try:
        created = parse_time(fetch_user(username)["created_at"])
        rows.append(row(f"▸ {'uptime':<10} {since(created)} on GitHub"))
    except Exception as error:  # noqa: BLE001
        warn("account age", error)

    activity = fetch_activity(username)
    if activity:
        rows += [row(), row(f"  {activity[0]}  {activity[1]}")]

    try:
        pushes = fetch_pushes(username)
    except Exception as error:  # noqa: BLE001
        warn("recent pushes", error)
        pushes = []
    if pushes:
        longest = max(width(repo) for _, repo, _ in pushes)
        rows.append(row())
        for message, repo, when in pushes:
            rows.append(row(f"  {clip(message, 38):<38}  {repo:<{longest}}  {when}"))

    rows.append(row())
    header = f"─ {username} "
    stamp = f" {NOW:%Y-%m-%d %H:%M} UTC ─"
    fill = "─" * (PANEL_WIDTH - 2 - width(header) - width(stamp))
    return "\n".join(
        [f"┌{header}{fill}{stamp}┐", *rows, f"└{'─' * (PANEL_WIDTH - 2)}┘"]
    )


def pick_repos(profile: dict, username: str, limit: int) -> list[dict]:
    """Featured repos: the `highlight` order if set, else most-starred."""
    repos = fetch_repos(username)
    by_name = {repo["name"].lower(): repo for repo in repos}
    highlight = profile.get("highlight", [])
    if highlight:
        chosen = [by_name[n.lower()] for n in highlight if n.lower() in by_name]
    else:
        chosen = sorted(
            (
                repo
                for repo in repos
                if not repo["fork"]
                and not repo["archived"]
                and repo["name"].lower() != username.lower()
            ),
            key=lambda r: r["stargazers_count"],
            reverse=True,
        )
    return chosen[:limit]


def build_selected_work(profile: dict, username: str, limit: int = 4) -> str:
    try:
        chosen = pick_repos(profile, username, limit)
    except Exception as error:  # noqa: BLE001
        warn("repositories", error)
        return "_Repository list unavailable. The API call failed on the last build._"

    if not chosen:
        return (
            "_Nothing to show yet. Push a repo, or list names in "
            "`highlight` in [data/profile.toml](data/profile.toml)._"
        )

    # Several repos have no GitHub description; [describe] fills the gaps.
    described = {k.lower(): v for k, v in profile.get("describe", {}).items()}
    lines = []
    for repo in chosen:
        facts = [repo["language"]] if repo["language"] else []
        if repo["stargazers_count"]:
            facts.append(f"★ {repo['stargazers_count']}")
        facts.append(f"updated {ago(parse_time(repo['pushed_at']))}")
        description = (
            described.get(repo["name"].lower())
            or repo["description"]
            or "_no description yet_"
        )
        lines.append(
            f"- **[{repo['name']}]({repo['html_url']})**  \n"
            f"  {description}  \n"
            f"  <sub>{', '.join(facts)}</sub>"
        )
    return "\n".join(lines)


def build_languages(username: str) -> str:
    """Languages across public repos, most-used first."""
    try:
        counts = Counter(
            repo["language"]
            for repo in fetch_repos(username)
            if repo["language"] and not repo["fork"]
        )
    except Exception as error:  # noqa: BLE001
        warn("language mix", error)
        return ""
    return "  ".join(f"`{name}` ×{n}" for name, n in counts.most_common(6))


def build_stack(profile: dict) -> str:
    captions = {
        "daily": "Every day",
        "know_well": "Know well",
        "poking_at": "Currently poking at",
    }
    lines = []
    for key, caption in captions.items():
        items = profile.get("stack", {}).get(key, [])
        if items:
            lines.append(f"**{caption}**  {'  '.join(f'`{i}`' for i in items)}")
    return "  \n".join(lines) or "_See the repos below._"


def build_fun_lines(profile: dict) -> str:
    lines = profile.get("fun", {}).get("lines", [])
    return "\n".join(f"- {line}" for line in lines)


def build_links(profile: dict, username: str) -> str:
    contact = profile.get("contact", {})
    links = [f"[github.com/{username}](https://github.com/{username})"]
    if contact.get("email"):
        links.append(f"[{contact['email']}](mailto:{contact['email']})")
    for key, url in contact.items():
        if key != "email" and url:
            links.append(f"[{url.split('//')[-1].rstrip('/')}]({url})")
    return "  \n".join(links)


# --------------------------------------------------------------------- main


TOP_LEVEL_KEYS = frozenset(
    ("template", "username", "name", "tagline", "blurb", "highlight",
     "open_to_work", "work_blurb")
)


def check_misplaced_keys(profile: dict) -> None:
    """Catch top-level keys that drifted under a [table] header.

    TOML assigns every key to the table above it, so appending
    `highlight = [...]` to the end of the file silently turns it into
    `describe.highlight` and the setting stops working. Loudly, not silently.
    """
    for table, value in profile.items():
        if not isinstance(value, dict):
            continue
        for stray in TOP_LEVEL_KEYS & value.keys():
            print(
                f"  ! '{stray}' is nested under [{table}] in profile.toml and is "
                f"being ignored, move it above the first [table] header",
                file=sys.stderr,
            )


def render(template: Path, destination: Path, profile: dict) -> None:
    username = profile["username"]

    work_notice = ""
    if profile.get("open_to_work") and profile.get("work_blurb"):
        work_notice = f"> **{profile['work_blurb']}**"

    tokens = {
        "{{name}}": profile.get("name", username),
        "{{tagline}}": profile.get("tagline", ""),
        "{{blurb}}": profile.get("blurb", "").strip(),
        "{{story}}": profile.get("story", "").strip(),
        "{{status_panel}}": build_panel(profile, username),
        "{{work_notice}}": work_notice,
        "{{selected_work_all}}": build_selected_work(profile, username, limit=8),
        "{{selected_work}}": build_selected_work(profile, username, limit=4),
        "{{languages}}": build_languages(username),
        "{{stack}}": build_stack(profile),
        "{{fun_lines}}": build_fun_lines(profile),
        "{{links}}": build_links(profile, username),
        "{{generated_at}}": f"{NOW:%Y-%m-%d %H:%M} UTC",
    }

    text = template.read_text(encoding="utf-8")
    # Drop the template's own instruction comment from the output.
    if text.startswith("<!--"):
        text = text.split("-->", 1)[1].lstrip()
    for token, value in tokens.items():
        text = text.replace(token, value)

    leftover = [t for t in tokens if t in text]
    if leftover:
        print(f"  ! unresolved tokens in {template.name}: {leftover}", file=sys.stderr)

    # Keep the stamp the previous run wrote when nothing else moved. The
    # stamp is the only token that differs every single time, so writing it
    # unconditionally would hand the workflow a diff to commit on every run
    # even when not one number on the page has changed. `--stamp` puts a
    # fresh time back once the workflow has confirmed there is a real change.
    if destination.is_file():
        previous = destination.read_text(encoding="utf-8")
        if STAMP_RE.sub("", previous) == STAMP_RE.sub("", text):
            text = previous

    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(text, encoding="utf-8")
    print(f"  {template.name:<22} → {destination.relative_to(ROOT)}")


def restamp(path: Path) -> int:
    """Put the current time into an already rendered page and nothing else.

    Separate from `render` so the workflow can decide, after seeing the real
    diff, whether this run earned a new stamp, without paying for a second
    pass over the API.
    """
    if not path.is_file():
        print(f"Nothing to stamp: {path}", file=sys.stderr)
        return 1
    text, count = STAMP_RE.subn(f"{NOW:%Y-%m-%d %H:%M} UTC",
                                path.read_text(encoding="utf-8"))
    if not count:
        print(f"  ! no stamp found in {path.name}", file=sys.stderr)
        return 1
    path.write_text(text, encoding="utf-8")
    print(f"  stamped {path.name} {NOW:%Y-%m-%d %H:%M} UTC")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--preview",
        action="store_true",
        help="render every variants/*.md into previews/ instead of the README",
    )
    parser.add_argument(
        "--stamp",
        action="store_true",
        help="only refresh the generated-at stamp in README.md",
    )
    args = parser.parse_args()

    if args.stamp:
        return restamp(OUTPUT)

    profile = tomllib.loads(PROFILE.read_text(encoding="utf-8"))
    check_misplaced_keys(profile)
    print(f"Building for {profile['username']}")

    if args.preview:
        templates = sorted(VARIANTS.glob("*.md"))
        if not templates:
            print(f"No templates in {VARIANTS}", file=sys.stderr)
            return 1
        for template in templates:
            render(template, PREVIEWS / template.name, profile)
    else:
        template = ROOT / profile.get("template", "variants/showcase.md")
        if not template.is_file():
            print(f"Template not found: {template}", file=sys.stderr)
            return 1
        render(template, OUTPUT, profile)
    return 0


if __name__ == "__main__":
    sys.exit(main())
