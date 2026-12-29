#!/usr/bin/env python3
"""Fetch GitHub profile stats & 52-week contribution calendar and generate profile SVGs.

Data sources:
  1. Primary: GitHub GraphQL API when GITHUB_TOKEN (or GH_TOKEN) is set.
  2. Fallback: Public GitHub REST API (/users/{login}) + public contributions
     calendar (github.com/users/{login}/contributions, with jogruber API fallback)
     when run locally without a token.
  3. --preview: Generates starter preview SVGs without network access.

Generates:
  - assets/stats.svg   (1200x198 glassmorphic telemetry cards + animated progress bars)
  - assets/pacman.svg  (1200x314 animated CONTRIBUTION MAZE arcade SVG)
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"
GITHUB_REST_USER_URL = "https://api.github.com/users/{login}"
GITHUB_CONTRIB_HTML_URL = "https://github.com/users/{login}/contributions"
FALLBACK_CONTRIB_JSON_URL = "https://github-contributions-api.jogruber.de/v4/{login}?y=last"
DEFAULT_USERNAME = "TMaanisha"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    name
    repositories(privacy: PUBLIC) {
      totalCount
    }
    followers {
      totalCount
    }
    following {
      totalCount
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
            color
          }
        }
      }
    }
  }
}
"""

LEVEL_MAP = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}

# Deep obsidian dark-mode emerald contribution palette
LEVEL_COLORS = {
    0: "#101828",
    1: "#0E4429",
    2: "#006D32",
    3: "#26A641",
    4: "#39D353",
}

LEVEL_STROKES = {
    0: "#1E293B",
    1: "#14532D",
    2: "#16A34A",
    3: "#22C55E",
    4: "#4ADE80",
}

MONTH_NAMES = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


@dataclass
class DayCell:
    date: str
    count: int
    level: int


@dataclass
class ProfileData:
    username: str
    repositories: Optional[int]
    followers: Optional[int]
    following: Optional[int]
    total_contributions: Optional[int]
    weeks: List[List[DayCell]]  # 52 columns x 7 rows
    updated_at: str
    source_label: str = "GRAPHQL API"
    is_preview: bool = False


def _http_get(url: str, username: str, accept: str = "application/vnd.github+json") -> str:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": f"{username}-profile-updater",
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _normalize_weeks(raw_days: List[DayCell]) -> List[List[DayCell]]:
    """Group arbitrary dated DayCells into exactly 52 Sunday-to-Saturday columns."""
    by_date: Dict[str, DayCell] = {d.date: d for d in raw_days if d.date}
    today = dt.date.today()
    # Sunday of the current week (Python weekday(): Mon=0..Sun=6)
    current_sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    start_sunday = current_sunday - dt.timedelta(weeks=51)

    weeks: List[List[DayCell]] = []
    for col in range(52):
        col_days: List[DayCell] = []
        for row in range(7):
            d = start_sunday + dt.timedelta(weeks=col, days=row)
            iso = d.isoformat()
            if iso in by_date:
                col_days.append(by_date[iso])
            else:
                col_days.append(DayCell(date=iso, count=0, level=0))
        weeks.append(col_days)
    return weeks


def fetch_github_graphql(username: str, token: str) -> ProfileData:
    """Query GitHub GraphQL API for user stats and 52-week contribution calendar."""
    payload = json.dumps({
        "query": GRAPHQL_QUERY,
        "variables": {"login": username},
    }).encode("utf-8")

    req = urllib.request.Request(
        GITHUB_GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{username}-profile-updater",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error contacting GitHub API: {exc.reason}") from exc

    data = json.loads(raw)
    if data.get("errors"):
        messages = "; ".join(err.get("message", str(err)) for err in data["errors"])
        raise RuntimeError(f"GitHub GraphQL error: {messages}")

    user = (data.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{username}' was not found.")

    calendar = user["contributionsCollection"]["contributionCalendar"]
    parsed_weeks: List[List[DayCell]] = []
    for week in calendar.get("weeks") or []:
        days: List[DayCell] = []
        for day in week.get("contributionDays") or []:
            level = LEVEL_MAP.get(day.get("contributionLevel", "NONE"), 0)
            count = int(day.get("contributionCount", 0))
            if count > 0 and level == 0:
                level = 1
            days.append(DayCell(date=day.get("date", ""), count=count, level=level))
        while len(days) < 7:
            days.append(DayCell(date="", count=0, level=0))
        parsed_weeks.append(days[:7])

    if len(parsed_weeks) > 52:
        parsed_weeks = parsed_weeks[-52:]
    while len(parsed_weeks) < 52:
        parsed_weeks.insert(0, [DayCell(date="", count=0, level=0) for _ in range(7)])

    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return ProfileData(
        username=user.get("login", username),
        repositories=int(user["repositories"]["totalCount"]),
        followers=int(user["followers"]["totalCount"]),
        following=int(user["following"]["totalCount"]),
        total_contributions=int(calendar.get("totalContributions", 0)),
        weeks=parsed_weeks,
        updated_at=now_utc,
        source_label="GRAPHQL API",
        is_preview=False,
    )


def _parse_github_contrib_html(markup: str) -> Tuple[List[DayCell], int]:
    """Parse GitHub's public contributions HTML fragment into DayCells."""
    # Map tooltip ID -> numeric contribution count
    tip_counts: Dict[str, int] = {}
    for tid, tip_text in re.findall(
        r'<tool-tip[^>]*\bfor="([^"]+)"[^>]*>(.*?)</tool-tip>',
        markup,
        flags=re.S | re.I,
    ):
        clean = html.unescape(re.sub(r"<[^>]+>", "", tip_text)).strip()
        if clean.lower().startswith("no contributions"):
            tip_counts[tid] = 0
        else:
            m = re.search(r"(\d[\d,]*)\s+contribution", clean, flags=re.I)
            if m:
                tip_counts[tid] = int(m.group(1).replace(",", ""))

    days: List[DayCell] = []
    for tag in re.findall(r"<td\b[^>]*data-date=\"[^\"]+\"[^>]*>", markup, flags=re.I):
        dm = re.search(r'data-date="([^"]+)"', tag)
        lm = re.search(r'data-level="(\d+)"', tag)
        im = re.search(r'\bid="([^"]+)"', tag)
        if not dm:
            continue
        date_str = dm.group(1)
        level = int(lm.group(1)) if lm else 0
        count = tip_counts.get(im.group(1), 0) if im else 0
        if count > 0 and level == 0:
            level = 1
        elif level > 0 and count == 0:
            # Estimate if tooltip parsing ever misses a day
            count = level
        days.append(DayCell(date=date_str, count=count, level=min(4, max(0, level))))

    total = sum(d.count for d in days)
    # Prefer header count ("123 contributions in the last year") when available
    hm = re.search(r"([\d,]+)\s+contributions?\s+in\s+(?:the\s+last\s+year|\d{4})", markup, flags=re.I)
    if hm:
        total = int(hm.group(1).replace(",", ""))
    return days, total


def fetch_github_rest_fallback(username: str) -> ProfileData:
    """Fetch public profile stats via GitHub REST API + public contributions calendar."""
    user_json = json.loads(
        _http_get(GITHUB_REST_USER_URL.format(login=username), username)
    )
    repos = int(user_json.get("public_repos", 0))
    followers = int(user_json.get("followers", 0))
    following = int(user_json.get("following", 0))
    login = user_json.get("login", username)

    days: List[DayCell] = []
    total_contribs = 0
    contrib_source = "REST API"

    # Attempt first-party GitHub public contributions endpoint first
    try:
        contrib_html = _http_get(
            GITHUB_CONTRIB_HTML_URL.format(login=login),
            login,
            accept="text/html",
        )
        days, total_contribs = _parse_github_contrib_html(contrib_html)
        if days:
            contrib_source = "REST + PUBLIC CALENDAR"
    except Exception as exc:
        print(f"Note: GitHub HTML calendar fallback skipped ({exc}).", file=sys.stderr)

    # Secondary public JSON fallback if HTML endpoint yields no cells
    if not days:
        try:
            j = json.loads(
                _http_get(
                    FALLBACK_CONTRIB_JSON_URL.format(login=login),
                    login,
                    accept="application/json",
                )
            )
            for item in j.get("contributions") or []:
                days.append(
                    DayCell(
                        date=str(item.get("date", "")),
                        count=int(item.get("count", 0)),
                        level=min(4, max(0, int(item.get("level", 0)))),
                    )
                )
            totals = j.get("total") or {}
            total_contribs = int(totals.get("lastYear") or sum(d.count for d in days))
            contrib_source = "REST + CONTRIB API"
        except Exception as exc:
            print(f"Note: Secondary contribution API skipped ({exc}).", file=sys.stderr)

    weeks = _normalize_weeks(days)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return ProfileData(
        username=login,
        repositories=repos,
        followers=followers,
        following=following,
        total_contributions=total_contribs,
        weeks=weeks,
        updated_at=now_utc,
        source_label=contrib_source,
        is_preview=False,
    )


def build_preview_profile(username: str) -> ProfileData:
    """Create starter preview data (no fabricated stats)."""
    today = dt.date.today()
    current_sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    start_sunday = current_sunday - dt.timedelta(weeks=51)

    weeks: List[List[DayCell]] = []
    for col in range(52):
        days: List[DayCell] = []
        for row in range(7):
            d = start_sunday + dt.timedelta(weeks=col, days=row)
            score = (col * 7 + row * 13) % 19
            wave = (col + row * 2) % 9
            if d > today:
                level = 0
            elif (col % 6 == 2 and row in (1, 2, 3, 4, 5)) or score in (0, 3, 7, 11):
                level = 3 if wave in (1, 4, 6) else 2
            elif score in (2, 5, 14) and wave % 2 == 0:
                level = 4
            elif score in (1, 6, 9, 16):
                level = 1
            else:
                level = 0
            days.append(DayCell(date=d.isoformat(), count=level * 2, level=level))
        weeks.append(days)

    return ProfileData(
        username=username,
        repositories=None,
        followers=None,
        following=None,
        total_contributions=None,
        weeks=weeks,
        updated_at="Awaiting first Actions sync",
        source_label="PREVIEW MODE",
        is_preview=True,
    )


def format_stat(value: Optional[int]) -> str:
    return "—" if value is None else f"{value:,}"


def _progress_width(value: Optional[int], cap: int, max_px: int = 232) -> int:
    if value is None:
        return 42
    if value <= 0:
        return 14
    ratio = min(1.0, max(0.12, value / cap))
    return int(round(ratio * max_px))


def render_stats_svg(profile: ProfileData) -> str:
    """Render assets/stats.svg (1200x198) with 4 telemetry cards & animated progress bars."""
    handle = html.escape(f"@{profile.username}")
    meta_text = (
        "PREVIEW MODE • RUN WORKFLOW TO SYNC LIVE"
        if profile.is_preview
        else f"{html.escape(profile.source_label)} • UPDATED {html.escape(profile.updated_at)}"
    )

    cards = [
        {
            "label": "REPOSITORIES",
            "sub": "Public Repositories" if not profile.is_preview else "Awaiting sync",
            "value": format_stat(profile.repositories),
            "bar_w": _progress_width(profile.repositories, cap=30),
            "accent": "#38BDF8",
            "accent2": "#7DD3FC",
            "tint": "#082F49",
            "icon": (
                '<path d="M 5 4 L 19 4 C 20.1 4 21 4.9 21 6 L 21 18 '
                'C 21 19.1 20.1 20 19 20 L 5 20 C 3.9 20 3 19.1 3 18 L 3 6 '
                'C 3 4.9 3.9 4 5 4 Z" fill="none" stroke="#38BDF8" stroke-width="1.7"/>'
                '<line x1="7.5" y1="9.5" x2="16.5" y2="9.5" stroke="#7DD3FC" stroke-width="1.6" stroke-linecap="round"/>'
                '<line x1="7.5" y1="14" x2="13.5" y2="14" stroke="#38BDF8" stroke-width="1.6" stroke-linecap="round"/>'
            ),
        },
        {
            "label": "FOLLOWERS",
            "sub": "Developer Network" if not profile.is_preview else "Awaiting sync",
            "value": format_stat(profile.followers),
            "bar_w": _progress_width(profile.followers, cap=100),
            "accent": "#A855F7",
            "accent2": "#D8B4FE",
            "tint": "#2E1065",
            "icon": (
                '<circle cx="9.5" cy="9" r="3.2" fill="none" stroke="#D8B4FE" stroke-width="1.6"/>'
                '<path d="M 3.8 19 C 3.8 15.5 6.3 13.7 9.5 13.7 C 12.7 13.7 15.2 15.5 15.2 19" '
                'fill="none" stroke="#A855F7" stroke-width="1.6" stroke-linecap="round"/>'
                '<circle cx="16.8" cy="9.8" r="2.3" fill="none" stroke="#A855F7" stroke-width="1.5"/>'
                '<path d="M 16.5 14.2 C 18.8 14.4 20.4 15.8 20.4 18.5" fill="none" stroke="#A855F7" stroke-width="1.5" stroke-linecap="round"/>'
            ),
        },
        {
            "label": "FOLLOWING",
            "sub": "Builders &amp; Designers" if not profile.is_preview else "Awaiting sync",
            "value": format_stat(profile.following),
            "bar_w": _progress_width(profile.following, cap=100),
            "accent": "#F472B6",
            "accent2": "#FBCFE8",
            "tint": "#4A044E",
            "icon": (
                '<path d="M 12 19.6 L 5.4 13.1 C 3.3 11.1 3.3 7.8 5.4 5.8 '
                'C 7.4 3.9 10.4 4.2 12 6.5 C 13.6 4.2 16.6 3.9 18.6 5.8 '
                'C 20.7 7.8 20.7 11.1 18.6 13.1 Z" fill="none" stroke="#F472B6" '
                'stroke-width="1.65" stroke-linejoin="round"/>'
            ),
        },
        {
            "label": "CONTRIBUTIONS",
            "sub": "Last 52 Weeks" if not profile.is_preview else "Awaiting sync",
            "value": format_stat(profile.total_contributions),
            "bar_w": _progress_width(profile.total_contributions, cap=600),
            "accent": "#34D399",
            "accent2": "#6EE7B7",
            "tint": "#064E3B",
            "icon": (
                '<rect x="3.5" y="3.5" width="7" height="7" rx="1.8" fill="#065F46" stroke="#34D399" stroke-width="1.3"/>'
                '<rect x="13.5" y="3.5" width="7" height="7" rx="1.8" fill="#34D399"/>'
                '<rect x="3.5" y="13.5" width="7" height="7" rx="1.8" fill="#10B981"/>'
                '<rect x="13.5" y="13.5" width="7" height="7" rx="1.8" fill="#6EE7B7"/>'
            ),
        },
    ]

    card_w = 272
    card_h = 122
    gap = 16
    start_x = 32
    start_y = 54

    defs_parts: List[str] = []
    cards_markup: List[str] = []

    for idx, c in enumerate(cards):
        x = start_x + idx * (card_w + gap)
        delay = f"{idx * 0.45:.2f}s"
        bar_w = c["bar_w"]
        defs_parts.append(
            f'<linearGradient id="stB{idx}" x1="0%" y1="0%" x2="100%" y2="100%">'
            f'<stop offset="0%" stop-color="{c["accent"]}" stop-opacity="0.88"/>'
            f'<stop offset="100%" stop-color="{c["accent2"]}" stop-opacity="0.22"/>'
            f'</linearGradient>'
            f'<radialGradient id="stG{idx}" cx="12%" cy="14%" r="76%">'
            f'<stop offset="0%" stop-color="{c["accent"]}" stop-opacity="0.2"/>'
            f'<stop offset="100%" stop-color="#070B14" stop-opacity="0"/>'
            f'</radialGradient>'
            f'<linearGradient id="stBar{idx}" x1="0%" y1="0%" x2="100%" y2="0%">'
            f'<stop offset="0%" stop-color="{c["accent"]}"/>'
            f'<stop offset="100%" stop-color="{c["accent2"]}"/>'
            f'</linearGradient>'
        )

        val_len = len(c["value"])
        val_size = 36 if val_len <= 6 else 30

        cards_markup.append(f"""
    <g transform="translate({x}, {start_y})">
      <rect x="0" y="0" width="{card_w}" height="{card_h}" rx="18" fill="#0B1324" fill-opacity="0.9"/>
      <rect x="0" y="0" width="{card_w}" height="{card_h}" rx="18" fill="url(#stG{idx})"/>
      <rect x="0" y="0" width="{card_w}" height="{card_h}" rx="18" fill="none" stroke="url(#stB{idx})" stroke-width="1.35">
        <animate attributeName="stroke-opacity" values="0.72;1;0.72" dur="3.6s" begin="{delay}" repeatCount="indefinite"/>
      </rect>
      <!-- Status pulse dot -->
      <circle cx="{card_w - 20}" cy="20" r="3.2" fill="{c['accent']}">
        <animate attributeName="opacity" values="1;0.32;1" dur="2.4s" begin="{delay}" repeatCount="indefinite"/>
      </circle>
      <!-- Glowing icon -->
      <rect x="18" y="16" width="40" height="40" rx="12" fill="{c['tint']}" fill-opacity="0.7" stroke="{c['accent']}" stroke-opacity="0.52" stroke-width="1"/>
      <g transform="translate(26, 24)">
        {c['icon']}
      </g>
      <!-- Label & Metric -->
      <text x="70" y="32" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10.2" font-weight="700" letter-spacing="1" fill="{c['accent2']}">{c['label']}</text>
      <text x="70" y="68" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Roboto, sans-serif" font-size="{val_size}" font-weight="800" fill="#F8FAFC">{html.escape(c['value'])}</text>
      <!-- Sub-caption -->
      <text x="20" y="92" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" fill="#64748B">{c['sub']}</text>
      <!-- Animated progress bar -->
      <rect x="20" y="102" width="232" height="6" rx="3" fill="#1E293B"/>
      <rect x="20" y="102" width="{bar_w}" height="6" rx="3" fill="url(#stBar{idx})">
        <animate attributeName="width" values="12;{bar_w};{bar_w}" keyTimes="0;0.35;1" dur="3.8s" begin="{delay}" repeatCount="indefinite"/>
      </rect>
    </g>""")

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 198" width="1200" height="198" role="img" aria-label="GitHub Telemetry Stats for {handle}">
  <defs>
    <linearGradient id="stBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#070B14"/>
      <stop offset="100%" stop-color="#0B0918"/>
    </linearGradient>
    <linearGradient id="stFrame" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.5"/>
      <stop offset="50%" stop-color="#334155" stop-opacity="0.44"/>
      <stop offset="100%" stop-color="#A855F7" stop-opacity="0.52"/>
    </linearGradient>
    <pattern id="stDots" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">
      <circle cx="1.2" cy="1.2" r="0.9" fill="#64748B" fill-opacity="0.18"/>
    </pattern>
    <clipPath id="stClip">
      <rect x="10" y="8" width="1180" height="182" rx="22"/>
    </clipPath>
    {''.join(defs_parts)}
  </defs>

  <g clip-path="url(#stClip)">
    <rect x="10" y="8" width="1180" height="182" fill="url(#stBg)"/>
    <rect x="10" y="8" width="1180" height="182" fill="url(#stDots)"/>

    <g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10.8">
      <path d="M 38 26 L 42.5 30.5 L 38 35 L 33.5 30.5 Z" fill="none" stroke="#38BDF8" stroke-width="1.4"/>
      <text x="52" y="34" fill="#E2E8F0" font-weight="700" letter-spacing="1.4">GITHUB TELEMETRY • {handle}</text>
      <text x="1164" y="34" text-anchor="end" fill="#64748B" font-size="9.5">{meta_text}</text>
    </g>
    {''.join(cards_markup)}
  </g>
  <rect x="10" y="8" width="1180" height="182" rx="22" fill="none" stroke="url(#stFrame)" stroke-width="1.35"/>
</svg>
"""


def compute_streaks(weeks: List[List[DayCell]]) -> Tuple[int, int]:
    days = [d for w in weeks for d in w if d.date]
    days.sort(key=lambda d: d.date)
    longest = 0
    run = 0
    for d in days:
        if d.count > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0
    current = 0
    for d in reversed(days):
        if d.count > 0:
            current += 1
        else:
            if current == 0 and d.date == dt.date.today().isoformat():
                continue
            break
    return longest, current


def build_serpentine_path(cols: int = 52, rows: int = 7) -> List[Tuple[int, int]]:
    path: List[Tuple[int, int]] = []
    for r in range(rows):
        if r % 2 == 0:
            for c in range(cols):
                path.append((c, r))
        else:
            for c in range(cols - 1, -1, -1):
                path.append((c, r))
    return path


def _fmt_num(val: float) -> str:
    return f"{val:.4f}".rstrip("0").rstrip(".") or "0"


def _build_counter_layers(
    step_values: List[Tuple[float, str]],
    x: float,
    y: float,
    anchor: str,
    fill: str,
    font_size: str,
    dur: str,
) -> str:
    """Emit crisp discrete text layers cycling through milestone values across [0,1]."""
    if not step_values:
        return ""
    layers: List[str] = []
    n = len(step_values)
    for i, (t_start, label) in enumerate(step_values):
        t_end = step_values[i + 1][0] if i + 1 < n else 0.9999
        if i == 0:
            kt = f"0;{_fmt_num(t_end)};1"
            vals = "1;0;0"
            init_op = "1"
        else:
            kt = f"0;{_fmt_num(t_start)};{_fmt_num(t_end)};1"
            vals = "0;1;0;0" if i + 1 < n else "0;1;1;1"
            init_op = "0"
        layers.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" '
            f'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
            f'font-size="{font_size}" font-weight="800" fill="{fill}" opacity="{init_op}">'
            f'{html.escape(label)}'
            f'<animate attributeName="opacity" values="{vals}" keyTimes="{kt}" '
            f'calcMode="discrete" dur="{dur}" repeatCount="indefinite"/>'
            f'</text>'
        )
    return "".join(layers)


def _build_ghost_svg(
    color: str,
    x_vals: List[str],
    y_vals: List[str],
    kt_str: str,
    opacity_vals: str,
    opacity_kt: str,
    dur: str,
    bob_delay: str,
) -> str:
    pts = ";".join(f"{xv},{yv}" for xv, yv in zip(x_vals, y_vals))
    return f"""
      <g opacity="0">
        <animate attributeName="opacity" values="{opacity_vals}" keyTimes="{opacity_kt}" dur="{dur}" repeatCount="indefinite"/>
        <animateTransform attributeName="transform" type="translate" values="{pts}" keyTimes="{kt_str}" dur="{dur}" repeatCount="indefinite"/>
        <g>
          <animateTransform attributeName="transform" type="translate" values="0,-1;0,1;0,-1" dur="0.46s" begin="{bob_delay}" repeatCount="indefinite"/>
          <path d="M -7.8 7.0 L -7.8 -1.2 A 7.8 7.8 0 0 1 7.8 -1.2 L 7.8 7.0 L 5.2 4.6 L 2.6 7.0 L 0 4.6 L -2.6 7.0 L -5.2 4.6 Z" fill="{color}"/>
          <path d="M -4.8 -4.4 A 5.2 5.2 0 0 1 2.8 -6.2" fill="none" stroke="#FFFFFF" stroke-opacity="0.45" stroke-width="1.2" stroke-linecap="round"/>
          <ellipse cx="-2.6" cy="-1.4" rx="2.0" ry="2.5" fill="#FFFFFF"/>
          <ellipse cx="2.8" cy="-1.4" rx="2.0" ry="2.5" fill="#FFFFFF"/>
          <circle cx="-1.8" cy="-1.2" r="1.2" fill="#070B14"/>
          <circle cx="3.6" cy="-1.2" r="1.2" fill="#070B14"/>
        </g>
      </g>"""


def render_pacman_svg(profile: ProfileData) -> str:
    """Render assets/pacman.svg (1200x314) — animated CONTRIBUTION MAZE arcade SVG."""
    cols = 52
    rows = 7
    grid_x = 76.0
    grid_y = 104.0
    pitch_x = 20.6
    pitch_y = 20.8
    cell_size = 16.0

    dur_sec = 38
    dur = f"{dur_sec}s"
    active_frac = 0.89

    def cell_center(col: int, row: int) -> Tuple[float, float]:
        return (
            grid_x + col * pitch_x + cell_size / 2.0,
            grid_y + row * pitch_y + cell_size / 2.0,
        )

    path = build_serpentine_path(cols, rows)
    total_steps = len(path)
    step_lookup = {pos: idx for idx, pos in enumerate(path)}

    # Month labels derived from week start dates
    month_labels: List[str] = []
    last_month = -1
    last_col_placed = -4
    for col in range(cols):
        first_date = next((d.date for d in profile.weeks[col] if d.date), "")
        if not first_date:
            continue
        try:
            m = int(first_date[5:7])
        except ValueError:
            continue
        if m != last_month and (col - last_col_placed) >= 3 and col <= cols - 2:
            mx = grid_x + col * pitch_x
            month_labels.append(
                f'<text x="{mx:.1f}" y="93" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
                f'font-size="10" fill="#64748B">{MONTH_NAMES[m - 1]}</text>'
            )
            last_month = m
            last_col_placed = col

    # Grid tiles & cumulative eaten count milestones
    base_tiles: List[str] = []
    commit_tiles: List[str] = []
    active_cells = 0
    eaten_at_step: List[int] = [0] * total_steps

    # First pass to build base tiles + count active commits in path order
    eaten_running = 0
    for step_idx, (col, row) in enumerate(path):
        day = profile.weeks[col][row]
        if day.level > 0:
            eaten_running += day.count if (day.count > 0) else 1
        eaten_at_step[step_idx] = eaten_running

    total_eaten_commits = eaten_running

    for col in range(cols):
        for row in range(rows):
            day = profile.weeks[col][row]
            x = grid_x + col * pitch_x
            y = grid_y + row * pitch_y
            base_tiles.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell_size}" height="{cell_size}" '
                f'rx="3.4" fill="{LEVEL_COLORS[0]}" stroke="{LEVEL_STROKES[0]}" stroke-width="0.7"/>'
            )
            if day.level > 0:
                active_cells += 1
                step_idx = step_lookup[(col, row)]
                t_eat = max(0.0020, min(0.8960, (step_idx / (total_steps - 1)) * active_frac))
                t_before = max(0.0005, t_eat - 0.0018)
                t_respawn_start = 0.918 + (col / cols) * 0.032
                t_respawn_end = min(0.992, t_respawn_start + 0.028)

                fill = LEVEL_COLORS[day.level]
                stroke = LEVEL_STROKES[day.level]
                title_txt = (
                    f"{day.date}: {day.count} contribution{'s' if day.count != 1 else ''}"
                    if (day.date and not profile.is_preview)
                    else "Preview contribution cell"
                )
                commit_tiles.append(
                    f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell_size}" height="{cell_size}" '
                    f'rx="3.4" fill="{fill}" stroke="{stroke}" stroke-width="0.65">'
                    f'<title>{html.escape(title_txt)}</title>'
                    f'<animate attributeName="opacity" values="1;1;0.08;0.08;1;1" '
                    f'keyTimes="0;{_fmt_num(t_before)};{_fmt_num(t_eat)};{_fmt_num(t_respawn_start)};{_fmt_num(t_respawn_end)};1" '
                    f'dur="{dur}" repeatCount="indefinite"/>'
                    f'</rect>'
                )

    # Build discrete milestone lists for SCORE & COMMITS EATEN HUD counters
    sample_count = 16
    score_milestones: List[Tuple[float, str]] = []
    commits_milestones: List[Tuple[float, str]] = []
    for k in range(sample_count + 1):
        idx = min(total_steps - 1, int(round(k * (total_steps - 1) / sample_count)))
        t_val = (idx / (total_steps - 1)) * active_frac
        eaten_val = eaten_at_step[idx]
        if k == sample_count and not profile.is_preview and profile.total_contributions:
            eaten_val = max(eaten_val, profile.total_contributions)
        score_val = eaten_val * 10
        score_milestones.append((t_val, f"{score_val:04d}" if score_val < 10000 else f"{score_val:,}"))
        commits_milestones.append((t_val, f"{eaten_val:,}"))

    # Deduplicate consecutive identical timestamps
    score_dedup: List[Tuple[float, str]] = []
    commits_dedup: List[Tuple[float, str]] = []
    for s, c in zip(score_milestones, commits_milestones):
        if not score_dedup or s[0] > score_dedup[-1][0]:
            score_dedup.append(s)
            commits_dedup.append(c)

    score_svg = _build_counter_layers(score_dedup, x=52, y=22, anchor="start", fill="#FACC15", font_size="12", dur=dur)
    commits_svg = _build_counter_layers(commits_dedup, x=112, y=22, anchor="start", fill="#34D399", font_size="12", dur=dur)

    # Full Pac-Man path coordinates
    pac_pts = [cell_center(c, r) for c, r in path]
    pac_key_times = [(i / (total_steps - 1)) * active_frac for i in range(total_steps)]
    pac_pts_ext = pac_pts + [pac_pts[-1], pac_pts[0]]
    pac_kt_ext = pac_key_times + [0.91, 1.0]
    pac_translate_vals = ";".join(f"{x:.1f},{y:.1f}" for x, y in pac_pts_ext)
    pac_kt_str = ";".join(_fmt_num(t) for t in pac_kt_ext)

    # Heading visibility toggle groups (right, left, down) so eye stays upright
    right_kt, right_v, left_kt, left_v, down_kt, down_v = [], [], [], [], [], []

    def _dir(i: int) -> str:
        if i >= len(path) - 1:
            return "right"
        c1, r1 = path[i]
        c2, r2 = path[i + 1]
        if r2 > r1:
            return "down"
        if c2 < c1:
            return "left"
        return "right"

    prev_d = ""
    for i in range(total_steps):
        d = _dir(i)
        if d != prev_d:
            ts = _fmt_num(pac_key_times[i])
            right_kt.append(ts); right_v.append("1" if d == "right" else "0")
            left_kt.append(ts); left_v.append("1" if d == "left" else "0")
            down_kt.append(ts); down_v.append("1" if d == "down" else "0")
            prev_d = d
    for kl, vl in ((right_kt, right_v), (left_kt, left_v), (down_kt, down_v)):
        kl.append("1")
        vl.append(vl[-1])

    # 3 colorful chasing ghosts
    ghosts_markup: List[str] = []
    for color, lag, bob_delay in (
        ("#FF4D6D", 4, "0s"),
        ("#F472B6", 7, "0.15s"),
        ("#38BDF8", 10, "0.30s"),
    ):
        gx = [f"{pac_pts[max(0, i - lag)][0]:.1f}" for i in range(total_steps)]
        gy = [f"{pac_pts[max(0, i - lag)][1]:.1f}" for i in range(total_steps)]
        gx.extend([gx[-1], f"{pac_pts[0][0]:.1f}"])
        gy.extend([gy[-1], f"{pac_pts[0][1]:.1f}"])
        t_emerge = max(0.004, (lag / (total_steps - 1)) * active_frac)
        t_prev = max(0.001, t_emerge - 0.002)
        op_kt = f"0;{_fmt_num(t_prev)};{_fmt_num(t_emerge)};0.895;0.92;1"
        ghosts_markup.append(
            _build_ghost_svg(color, gx, gy, pac_kt_str, "0;0;1;1;0;0", op_kt, dur, bob_delay)
        )

    pac_op_kt = "0;0.895;0.92;0.98;0.995;1"
    pac_op_val = "1;1;0;0;1;1"

    longest, current = compute_streaks(profile.weeks)
    if profile.is_preview:
        footer_left = "PREVIEW GRID • RUN `python scripts/update_profile.py` OR GITHUB ACTION TO SYNC REAL DATA"
    else:
        total_display = profile.total_contributions or total_eaten_commits
        footer_left = (
            f"{html.escape(profile.source_label)} • {total_display:,} contributions • "
            f"{active_cells} active days • Longest {longest}d • Current {current}d"
        )

    legend_rects = [
        f'<rect x="{1042 + i * 20}" y="271" width="14" height="14" rx="3" '
        f'fill="{LEVEL_COLORS[i]}" stroke="{LEVEL_STROKES[i]}" stroke-width="0.7"/>'
        for i in range(5)
    ]

    # Pac-Man chomp paths (radius 8.8)
    m_open = "M 0 0 L 7.0 -5.4 A 8.8 8.8 0 1 0 7.0 5.4 Z"
    m_mid = "M 0 0 L 8.4 -2.6 A 8.8 8.8 0 1 0 8.4 2.6 Z"
    m_shut = "M 0 0 L 8.8 -0.2 A 8.8 8.8 0 1 0 8.8 0.2 Z"
    chomp_vals = f"{m_open};{m_mid};{m_shut};{m_mid};{m_open}"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 314" width="1200" height="314" role="img" aria-label="CONTRIBUTION MAZE — animated Pac-Man eating 52-week GitHub commits">
  <defs>
    <linearGradient id="pmBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#050811"/>
      <stop offset="50%" stop-color="#070B14"/>
      <stop offset="100%" stop-color="#0B0918"/>
    </linearGradient>
    <linearGradient id="pmFrame" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.58"/>
      <stop offset="50%" stop-color="#334155" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="#A855F7" stop-opacity="0.58"/>
    </linearGradient>
    <linearGradient id="pmTitleGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#38BDF8"/>
      <stop offset="50%" stop-color="#A855F7"/>
      <stop offset="100%" stop-color="#34D399"/>
    </linearGradient>
    <radialGradient id="pmGlow" cx="50%" cy="0%" r="68%">
      <stop offset="0%" stop-color="#38BDF8" stop-opacity="0.1"/>
      <stop offset="100%" stop-color="#070B14" stop-opacity="0"/>
    </radialGradient>
    <pattern id="pmDots" x="0" y="0" width="24" height="24" patternUnits="userSpaceOnUse">
      <circle cx="1.2" cy="1.2" r="0.9" fill="#64748B" fill-opacity="0.18"/>
    </pattern>
    <filter id="pacGlow" x="-60%" y="-60%" width="220%" height="220%">
      <feGaussianBlur stdDeviation="2.4" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
    <clipPath id="pmClip">
      <rect x="10" y="8" width="1180" height="298" rx="22"/>
    </clipPath>
  </defs>

  <g clip-path="url(#pmClip)">
    <rect x="10" y="8" width="1180" height="298" fill="url(#pmBg)"/>
    <rect x="10" y="8" width="1180" height="298" fill="url(#pmGlow)"/>
    <rect x="10" y="8" width="1180" height="298" fill="url(#pmDots)"/>

    <!-- Arcade HUD Header -->
    <g transform="translate(32, 24)">
      <!-- Title -->
      <path d="M 10 17 L 19 10.5 A 11 11 0 1 0 19 23.5 Z" fill="#FACC15"/>
      <circle cx="12" cy="10.2" r="1.4" fill="#070B14"/>
      <text x="32" y="22.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="16" font-weight="800" letter-spacing="2" fill="url(#pmTitleGrad)">CONTRIBUTION MAZE</text>

      <!-- SCORE pill -->
      <g transform="translate(320, 0)">
        <rect x="0" y="0" width="136" height="33" rx="10" fill="#0B1324" stroke="#FACC15" stroke-opacity="0.45" stroke-width="1"/>
        <text x="12" y="21.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" font-weight="700" fill="#94A3B8">SCORE</text>
        {score_svg}
      </g>

      <!-- LIVES ♥♥♥ pill -->
      <g transform="translate(470, 0)">
        <rect x="0" y="0" width="128" height="33" rx="10" fill="#0B1324" stroke="#FF4D6D" stroke-opacity="0.48" stroke-width="1"/>
        <text x="13" y="21.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" font-weight="700" fill="#94A3B8">LIVES</text>
        <text x="58" y="21.8" font-size="14" fill="#FF4D6D">♥♥♥</text>
      </g>

      <!-- COMMITS EATEN pill -->
      <g transform="translate(612, 0)">
        <rect x="0" y="0" width="192" height="33" rx="10" fill="#0B1324" stroke="#34D399" stroke-opacity="0.48" stroke-width="1"/>
        <text x="12" y="21.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" font-weight="700" fill="#94A3B8">COMMITS EATEN</text>
        {commits_svg}
      </g>

      <!-- AUTOPILOT • LIVE LOOP pill + mini ghosts -->
      <g transform="translate(818, 0)">
        <rect x="0" y="0" width="318" height="33" rx="10" fill="#0B1324" stroke="#38BDF8" stroke-opacity="0.48" stroke-width="1"/>
        <circle cx="16" cy="16.5" r="3.6" fill="#34D399">
          <animate attributeName="opacity" values="1;0.35;1" dur="1.8s" repeatCount="indefinite"/>
        </circle>
        <text x="27" y="21" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.8" font-weight="700" letter-spacing="0.7" fill="#E2E8F0">AUTOPILOT • LIVE LOOP</text>
        <!-- Synced progress bar -->
        <rect x="192" y="13" width="110" height="7" rx="3.5" fill="#1E293B"/>
        <rect x="192" y="13" width="0" height="7" rx="3.5" fill="url(#pmTitleGrad)">
          <animate attributeName="width" values="0;110;110;0;0" keyTimes="0;0.89;0.92;0.98;1" dur="{dur}" repeatCount="indefinite"/>
        </rect>
      </g>
    </g>

    <!-- Inner Maze Frame -->
    <rect x="28" y="72" width="1144" height="190" rx="16" fill="#050811" fill-opacity="0.8" stroke="#1E293B" stroke-width="1.1"/>

    <!-- Month labels -->
    <g>{''.join(month_labels)}</g>

    <!-- Day labels -->
    <g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="#64748B">
      <text x="41" y="136">Mon</text>
      <text x="41" y="177.5">Wed</text>
      <text x="41" y="219">Fri</text>
    </g>

    <!-- Base maze slots -->
    <g>{''.join(base_tiles)}</g>

    <!-- Actual green contribution commits (eaten smoothly as Pac-Man passes) -->
    <g>{''.join(commit_tiles)}</g>

    <!-- 3 Colorful Chasing Ghosts -->
    <g>{''.join(ghosts_markup)}</g>

    <!-- Animated Chomping Pac-Man -->
    <g filter="url(#pacGlow)">
      <animate attributeName="opacity" values="{pac_op_val}" keyTimes="{pac_op_kt}" dur="{dur}" repeatCount="indefinite"/>
      <animateTransform attributeName="transform" type="translate" values="{pac_translate_vals}" keyTimes="{pac_kt_str}" dur="{dur}" repeatCount="indefinite"/>
      <!-- Right -->
      <g opacity="1">
        <animate attributeName="opacity" values="{';'.join(right_v)}" keyTimes="{';'.join(right_kt)}" calcMode="discrete" dur="{dur}" repeatCount="indefinite"/>
        <path d="{m_open}" fill="#FACC15">
          <animate attributeName="d" values="{chomp_vals}" dur="0.25s" repeatCount="indefinite"/>
        </path>
        <circle cx="1.6" cy="-4.2" r="1.25" fill="#070B14"/>
      </g>
      <!-- Left -->
      <g opacity="0" transform="scale(-1 1)">
        <animate attributeName="opacity" values="{';'.join(left_v)}" keyTimes="{';'.join(left_kt)}" calcMode="discrete" dur="{dur}" repeatCount="indefinite"/>
        <path d="{m_open}" fill="#FACC15">
          <animate attributeName="d" values="{chomp_vals}" dur="0.25s" repeatCount="indefinite"/>
        </path>
        <circle cx="1.6" cy="-4.2" r="1.25" fill="#070B14"/>
      </g>
      <!-- Down -->
      <g opacity="0" transform="rotate(90)">
        <animate attributeName="opacity" values="{';'.join(down_v)}" keyTimes="{';'.join(down_kt)}" calcMode="discrete" dur="{dur}" repeatCount="indefinite"/>
        <path d="{m_open}" fill="#FACC15">
          <animate attributeName="d" values="{chomp_vals}" dur="0.25s" repeatCount="indefinite"/>
        </path>
        <circle cx="1.6" cy="-4.2" r="1.25" fill="#070B14"/>
      </g>
    </g>

    <!-- Footer status & legend -->
    <g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10">
      <circle cx="38" cy="278" r="3.4" fill="{'#FACC15' if profile.is_preview else '#34D399'}">
        <animate attributeName="opacity" values="1;0.4;1" dur="2s" repeatCount="indefinite"/>
      </circle>
      <text x="50" y="281.5" fill="#94A3B8">{html.escape(footer_left)}</text>
      <text x="1032" y="281.5" text-anchor="end" fill="#64748B">Less</text>
      {''.join(legend_rects)}
      <text x="1146" y="281.5" fill="#64748B">More</text>
    </g>
  </g>
  <rect x="10" y="8" width="1180" height="298" rx="22" fill="none" stroke="url(#pmFrame)" stroke-width="1.4"/>
</svg>
"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate GitHub profile stats.svg and pacman.svg."
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("GITHUB_USERNAME") or DEFAULT_USERNAME,
        help=f"GitHub username (default: {DEFAULT_USERNAME})",
    )
    parser.add_argument(
        "--out-dir",
        default=str(Path(__file__).resolve().parent.parent / "assets"),
        help="Output directory for generated SVGs (default: ../assets)",
    )
    parser.add_argument(
        "--preview",
        action="store_true",
        help="Generate starter preview SVGs without network calls.",
    )
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if args.preview:
        print(f"Generating starter preview SVGs for @{args.username}...")
        profile = build_preview_profile(args.username)
    elif token:
        print(f"Fetching GitHub GraphQL profile for @{args.username}...")
        profile = fetch_github_graphql(args.username, token)
    else:
        print(f"No GITHUB_TOKEN found; falling back to public REST API for @{args.username}...")
        try:
            profile = fetch_github_rest_fallback(args.username)
        except Exception as exc:
            print(
                f"Error fetching live public data ({exc}). "
                "Set GITHUB_TOKEN or pass --preview for offline starter SVGs.",
                file=sys.stderr,
            )
            return 1

    stats_path = out_dir / "stats.svg"
    pacman_path = out_dir / "pacman.svg"

    stats_path.write_text(render_stats_svg(profile), encoding="utf-8")
    pacman_path.write_text(render_pacman_svg(profile), encoding="utf-8")

    print(f"Wrote {stats_path}")
    print(f"Wrote {pacman_path}")
    if not profile.is_preview:
        print(
            f"Summary ({profile.source_label}): repos={profile.repositories}, "
            f"followers={profile.followers}, following={profile.following}, "
            f"contributions={profile.total_contributions}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
