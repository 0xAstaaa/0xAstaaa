#!/usr/bin/env python3
"""Generate a contribution stats card (public + private) for the profile README.

Reads aggregate contribution data from the GitHub GraphQL API as the
authenticated user, which includes activity in private repositories, and
renders an SVG. Only aggregate numbers are written out -- never repository
names, commit messages or any other private detail.

Environment:
  GH_USERNAME  GitHub login to report on (defaults to the token's own user).
  GH_TOKEN     Personal access token with the `read:user` scope.
  OUT_DIR      Where to write the output files (default: repository root).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

API_URL = "https://api.github.com/graphql"
USER_AGENT = "contribution-stats-card"

# GitHub dark theme.
THEME = {
    "bg": "#0d1117",
    "border": "#30363d",
    "title": "#58a6ff",
    "text": "#c9d1d9",
    "muted": "#8b949e",
    "empty": "#161b22",
    "empty_stroke": "#1f242c",
    "levels": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
}

FONT = ("-apple-system,BlinkMacSystemFont,Segoe UI,Helvetica,Arial,"
        "sans-serif")

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

CREATED_AT_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    createdAt
  }
}
"""

WINDOW_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            weekday
            contributionCount
          }
        }
      }
    }
  }
}
"""


# --------------------------------------------------------------------------
# API access
# --------------------------------------------------------------------------

def graphql(query: str, variables: dict, token: str, attempts: int = 4) -> dict:
    """POST a GraphQL query, retrying transient failures with backoff."""
    payload = json.dumps({"query": query, "variables": variables}).encode()
    headers = {
        "Authorization": "bearer " + token,
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    }

    last_error = None
    for attempt in range(attempts):
        request = urllib.request.Request(API_URL, data=payload, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.loads(response.read().decode())
            if body.get("errors"):
                raise RuntimeError("GraphQL error: " + json.dumps(body["errors"]))
            return body["data"]
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")[:400]
            if error.code in (401, 403) and "rate limit" not in detail.lower():
                raise RuntimeError(
                    "GitHub rejected the token (HTTP %d). Check that the "
                    "GH_TOKEN secret is set and has the read:user scope.\n%s"
                    % (error.code, detail)
                ) from None
            last_error = RuntimeError("HTTP %d: %s" % (error.code, detail))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            last_error = error

        if attempt < attempts - 1:
            delay = 2 ** attempt
            print("Request failed (%s), retrying in %ds" % (last_error, delay),
                  file=sys.stderr)
            time.sleep(delay)

    raise RuntimeError("GitHub API request failed after %d attempts: %s"
                       % (attempts, last_error))


def iso(moment: dt.datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def yearly_windows(created_at: dt.datetime, now: dt.datetime):
    """Yield (from, to) pairs covering the account's whole lifetime.

    contributionsCollection accepts a window of at most one year, so lifetime
    totals have to be summed window by window.
    """
    start = created_at
    while start < now:
        end = min(start + dt.timedelta(days=365), now)
        yield start, end
        start = end + dt.timedelta(seconds=1)


def collect(login: str, token: str) -> dict:
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

    profile = graphql(CREATED_AT_QUERY, {"login": login}, token)["user"]
    if profile is None:
        raise RuntimeError("No such GitHub user: %s" % login)
    login = profile["login"]
    created_at = dt.datetime.strptime(
        profile["createdAt"], "%Y-%m-%dT%H:%M:%SZ"
    ).replace(tzinfo=dt.timezone.utc)

    lifetime = {
        "commits": 0,
        "pull_requests": 0,
        "issues": 0,
        "reviews": 0,
        "private": 0,
        "contributions": 0,
    }

    for window_from, window_to in yearly_windows(created_at, now):
        data = graphql(
            WINDOW_QUERY,
            {"login": login, "from": iso(window_from), "to": iso(window_to)},
            token,
        )
        collection = data["user"]["contributionsCollection"]
        lifetime["commits"] += collection["totalCommitContributions"]
        lifetime["pull_requests"] += collection["totalPullRequestContributions"]
        lifetime["issues"] += collection["totalIssueContributions"]
        lifetime["reviews"] += collection["totalPullRequestReviewContributions"]
        lifetime["private"] += collection["restrictedContributionsCount"]
        lifetime["contributions"] += (
            collection["contributionCalendar"]["totalContributions"]
        )
        print("  %s -> %s: %d commits (%d private contributions)" % (
            window_from.date(), window_to.date(),
            collection["totalCommitContributions"],
            collection["restrictedContributionsCount"],
        ))

    # The trailing 365 days drive the heatmap.
    recent = graphql(
        WINDOW_QUERY,
        {"login": login,
         "from": iso(now - dt.timedelta(days=364)),
         "to": iso(now)},
        token,
    )["user"]["contributionsCollection"]

    weeks = [
        [
            {
                "date": day["date"],
                "weekday": day["weekday"],
                "count": day["contributionCount"],
            }
            for day in week["contributionDays"]
        ]
        for week in recent["contributionCalendar"]["weeks"]
    ]

    return {
        "username": login,
        "member_since": created_at.date().isoformat(),
        "generated_at": iso(now),
        "lifetime": lifetime,
        "last_year": {
            "commits": recent["totalCommitContributions"],
            "pull_requests": recent["totalPullRequestContributions"],
            "issues": recent["totalIssueContributions"],
            "reviews": recent["totalPullRequestReviewContributions"],
            "private": recent["restrictedContributionsCount"],
            "contributions": recent["contributionCalendar"]["totalContributions"],
        },
        "weeks": weeks,
    }


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

CELL = 13
GAP = 2
PITCH = CELL + GAP
PAD = 22
LABEL_W = 30


def escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def quartiles(counts) -> tuple:
    """Cutoffs splitting the active days into four roughly even bands.

    Scaling against the busiest day instead would flatten the whole year
    whenever a single outlier day is far above the rest.
    """
    active = sorted(count for count in counts if count > 0)
    if not active:
        return (1, 2, 3)

    def at(fraction: float) -> int:
        return active[min(len(active) - 1, int(len(active) * fraction))]

    first = at(0.25)
    second = max(at(0.50), first + 1)
    third = max(at(0.75), second + 1)
    return (first, second, third)


def group(count: int, cutoffs: tuple) -> int:
    """Bucket a day's contribution count into one of five intensity levels."""
    if count <= 0:
        return 0
    for level, cutoff in enumerate(cutoffs, start=1):
        if count <= cutoff:
            return level
    return 4


def thousands(value: int) -> str:
    return format(int(value), ",")


def render(stats: dict) -> str:
    weeks = stats["weeks"]
    grid_x = PAD + LABEL_W
    grid_y = 158
    grid_w = len(weeks) * PITCH - GAP
    width = grid_x + grid_w + PAD
    height = grid_y + 7 * PITCH - GAP + 46

    counts = [day["count"] for week in weeks for day in week]
    cutoffs = quartiles(counts)
    active_days = sum(1 for count in counts if count > 0)

    parts = []

    # Day cells.
    for index, week in enumerate(weeks):
        for day in week:
            level = group(day["count"], cutoffs)
            x = grid_x + index * PITCH
            y = grid_y + day["weekday"] * PITCH
            stroke = ""
            if level == 0:
                stroke = ' stroke="%s" stroke-width="1"' % THEME["empty_stroke"]
            parts.append(
                '<rect x="%d" y="%d" width="%d" height="%d" rx="3" '
                'fill="%s"%s><title>%s: %s</title></rect>'
                % (x, y, CELL, CELL, THEME["levels"][level], stroke,
                   day["date"],
                   "no contributions" if day["count"] == 0
                   else "%s contribution%s" % (thousands(day["count"]),
                                               "" if day["count"] == 1 else "s"))
            )

    # Month labels.
    seen = set()
    for index, week in enumerate(weeks):
        first = week[0]["date"]
        year, month, dom = (int(piece) for piece in first.split("-"))
        if dom <= 7 and month not in seen:
            seen.add(month)
            parts.append(
                '<text x="%d" y="%d" fill="%s" font-size="10" '
                'font-family="%s">%s</text>'
                % (grid_x + index * PITCH, grid_y - 8, THEME["muted"], FONT,
                   MONTHS[month - 1])
            )

    # Weekday labels.
    for weekday, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        parts.append(
            '<text x="%d" y="%d" fill="%s" font-size="9" font-family="%s">'
            '%s</text>'
            % (PAD, grid_y + weekday * PITCH + CELL - 3, THEME["muted"], FONT,
               label)
        )

    # Legend.
    legend_y = grid_y + 7 * PITCH + 10
    legend_x = width - PAD - 5 * PITCH - 62
    parts.append(
        '<text x="%d" y="%d" fill="%s" font-size="10" font-family="%s">Less'
        '</text>' % (legend_x, legend_y + 10, THEME["muted"], FONT)
    )
    for level in range(5):
        x = legend_x + 28 + level * PITCH
        stroke = (' stroke="%s" stroke-width="1"' % THEME["empty_stroke"]
                  if level == 0 else "")
        parts.append(
            '<rect x="%d" y="%d" width="%d" height="%d" rx="3" fill="%s"%s/>'
            % (x, legend_y, 11, 11, THEME["levels"][level], stroke)
        )
    parts.append(
        '<text x="%d" y="%d" fill="%s" font-size="10" font-family="%s">More'
        '</text>' % (legend_x + 28 + 5 * PITCH + 2, legend_y + 10,
                     THEME["muted"], FONT)
    )

    # Stat tiles.
    tiles = [
        (thousands(stats["lifetime"]["commits"]), "commits all time"),
        (thousands(stats["last_year"]["commits"]), "commits past year"),
        (thousands(stats["lifetime"]["private"]), "private contributions"),
        ("%s / 365" % thousands(active_days), "active days"),
    ]
    inner = width - 2 * PAD
    step = inner / len(tiles)
    for index, (value, label) in enumerate(tiles):
        x = PAD + index * step
        parts.append(
            '<text x="%.1f" y="98" fill="%s" font-size="23" font-weight="700" '
            'font-family="%s">%s</text>'
            % (x, THEME["text"], FONT, escape(value))
        )
        parts.append(
            '<text x="%.1f" y="117" fill="%s" font-size="10.5" '
            'font-family="%s" letter-spacing="0.6">%s</text>'
            % (x, THEME["muted"], FONT, escape(label))
        )

    updated = stats["generated_at"][:10]

    return """<svg xmlns="http://www.w3.org/2000/svg" width="100%" \
viewBox="0 0 {width} {height}" role="img" \
aria-label="{user} contribution summary including private activity">
  <rect x="0.5" y="0.5" width="{inner_w}" height="{inner_h}" rx="8" \
fill="{bg}" stroke="{border}"/>
  <text x="{pad}" y="42" fill="{title}" font-size="17" font-weight="700" \
font-family="{font}">{user} &#183; contribution summary</text>
  <text x="{pad}" y="62" fill="{muted}" font-size="11" \
font-family="{font}">Public and private activity combined &#183; member \
since {since}</text>
  <text x="{right}" y="42" fill="{muted}" font-size="11" \
font-family="{font}" text-anchor="end">updated {updated}</text>
  <line x1="{pad}" y1="133" x2="{right}" y2="133" stroke="{border}"/>
{body}
  <text x="{pad}" y="{note_y}" fill="{muted}" font-size="10" \
font-family="{font}">Private repository names, code and commit details are \
never exposed.</text>
</svg>
""".format(
        width=width,
        height=height,
        inner_w=width - 1,
        inner_h=height - 1,
        pad=PAD,
        right=width - PAD,
        bg=THEME["bg"],
        border=THEME["border"],
        title=THEME["title"],
        muted=THEME["muted"],
        font=FONT,
        user=escape(stats["username"]),
        since=escape(stats["member_since"]),
        updated=escape(updated),
        note_y=legend_y + 10,
        body="\n".join("  " + part for part in parts),
    )


# --------------------------------------------------------------------------

def main() -> int:
    token = os.environ.get("GH_TOKEN", "").strip()
    if not token:
        print("GH_TOKEN is not set. Add a personal access token with the "
              "read:user scope as a repository secret and pass it in as "
              "GH_TOKEN.", file=sys.stderr)
        return 1

    login = os.environ.get("GH_USERNAME", "").strip()
    if not login:
        viewer = graphql("query { viewer { login } }", {}, token)
        login = viewer["viewer"]["login"]

    out_dir = os.environ.get("OUT_DIR", ".")
    os.makedirs(out_dir, exist_ok=True)

    print("Collecting contribution data for %s" % login)
    stats = collect(login, token)

    svg_path = os.path.join(out_dir, "contribution-stats.svg")
    json_path = os.path.join(out_dir, "contribution-stats.json")

    with open(svg_path, "w", encoding="utf-8") as handle:
        handle.write(render(stats))
    with open(json_path, "w", encoding="utf-8") as handle:
        json.dump(stats, handle, indent=2)
        handle.write("\n")

    print("\n%s: %s commits all time, %s in the past year, "
          "%s private contributions all time"
          % (login,
             thousands(stats["lifetime"]["commits"]),
             thousands(stats["last_year"]["commits"]),
             thousands(stats["lifetime"]["private"])))
    if stats["lifetime"]["private"] == 0:
        print("WARNING: private contributions came back as 0. If that is "
              "wrong, the token is missing the read:user scope, or private "
              "contributions are not being reported for this account.",
              file=sys.stderr)
    print("Wrote %s and %s" % (svg_path, json_path))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        print("ERROR: %s" % error, file=sys.stderr)
        sys.exit(1)
