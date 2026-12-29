#!/usr/bin/env python3
"""Fetch GitHub profile stats via GraphQL API and generate dark-mode profile SVGs.

Generates:
  - assets/stats.svg   (4 glassmorphic neon-bordered stat cards)
  - assets/pacman.svg  (Animated 52-week CONTRIBUTION MAZE with Pac-Man & 3 ghosts)

Usage:
  Live mode (GitHub Actions or local with token):
      GITHUB_TOKEN=ghp_... python scripts/update_profile.py

  Preview mode (generates starter/preview SVGs without calling the API):
      python scripts/update_profile.py --preview
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"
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

# Dark-mode emerald contribution palette (matches GitHub dark theme + neon sheen)
LEVEL_COLORS = {
    0: "#11192a",
    1: "#0e4429",
    2: "#006d32",
    3: "#26a641",
    4: "#39d353",
}

LEVEL_STROKES = {
    0: "#1d2a42",
    1: "#14532d",
    2: "#15803d",
    3: "#22c55e",
    4: "#4ade80",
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
    is_preview: bool = False


def fetch_github_profile(username: str, token: str) -> ProfileData:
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
    raw_weeks = calendar.get("weeks") or []

    parsed_weeks: List[List[DayCell]] = []
    for week in raw_weeks:
        days: List[DayCell] = []
        for day in week.get("contributionDays") or []:
            level = LEVEL_MAP.get(day.get("contributionLevel", "NONE"), 0)
            count = int(day.get("contributionCount", 0))
            if count > 0 and level == 0:
                level = 1
            days.append(DayCell(date=day.get("date", ""), count=count, level=level))
        # Ensure each column has 7 slots (Sunday -> Saturday)
        while len(days) < 7:
            days.append(DayCell(date="", count=0, level=0))
        parsed_weeks.append(days[:7])

    # Keep the most recent 52 weeks (left-pad with empty weeks if fewer)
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
        is_preview=False,
    )


def build_preview_profile(username: str) -> ProfileData:
    """Create starter preview profile data (no fabricated user counts).

    Stats display sleek em-dashes until synced via GitHub Actions with GITHUB_TOKEN,
    while the maze uses a clean deterministic preview pattern so animations work
    immediately after pushing to main.
    """
    today = dt.date.today()
    # Align grid start to Sunday 51 weeks before current week
    current_sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    start_sunday = current_sunday - dt.timedelta(weeks=51)

    weeks: List[List[DayCell]] = []
    for col in range(52):
        days: List[DayCell] = []
        for row in range(7):
            d = start_sunday + dt.timedelta(weeks=col, days=row)
            # Deterministic aesthetic wave + cluster pattern for starter preview
            score = ((col * 7 + row * 13) % 19)
            wave = ((col + row * 2) % 9)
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
        is_preview=True,
    )


def format_stat(value: Optional[int]) -> str:
    """Format an integer stat with commas, or return an em-dash in preview mode."""
    if value is None:
        return "—"
    return f"{value:,}"


def render_stats_svg(profile: ProfileData) -> str:
    """Render assets/stats.svg with four glassmorphic neon-bordered stat cards."""
    handle = html.escape(f"@{profile.username}")
    meta_text = (
        "PREVIEW • RUN ACTION TO SYNC LIVE"
        if profile.is_preview
        else f"UPDATED {html.escape(profile.updated_at)}"
    )

    cards = [
        {
            "label": "REPOSITORIES",
            "sub": "Public Projects" if not profile.is_preview else "Syncing via GraphQL",
            "value": format_stat(profile.repositories),
            "accent": "#22d3ee",
            "accent2": "#38bdf8",
            "tint": "#083344",
            "icon": (
                '<path d="M 10 4 L 18 4 C 19.1 4 20 4.9 20 6 L 20 18 '
                'C 20 19.1 19.1 20 18 20 L 6 20 C 4.9 20 4 19.1 4 18 L 4 6 '
                'C 4 4.9 4.9 4 6 4 Z" fill="none" stroke="#22d3ee" stroke-width="1.6"/>'
                '<line x1="8" y1="9.5" x2="16" y2="9.5" stroke="#67e8f9" stroke-width="1.5" stroke-linecap="round"/>'
                '<line x1="8" y1="13.5" x2="13.5" y2="13.5" stroke="#22d3ee" stroke-width="1.5" stroke-linecap="round"/>'
            ),
        },
        {
            "label": "FOLLOWERS",
            "sub": "GitHub Community" if not profile.is_preview else "Syncing via GraphQL",
            "value": format_stat(profile.followers),
            "accent": "#a78bfa",
            "accent2": "#c4b5fd",
            "tint": "#2e1065",
            "icon": (
                '<circle cx="9.5" cy="9" r="3" fill="none" stroke="#c4b5fd" stroke-width="1.6"/>'
                '<path d="M 4 18.5 C 4 15.2 6.5 13.5 9.5 13.5 C 12.5 13.5 15 15.2 15 18.5" '
                'fill="none" stroke="#a78bfa" stroke-width="1.6" stroke-linecap="round"/>'
                '<circle cx="16.2" cy="9.8" r="2.2" fill="none" stroke="#a78bfa" stroke-width="1.4"/>'
                '<path d="M 16 14 C 18.3 14.1 20 15.5 20 18" fill="none" stroke="#a78bfa" stroke-width="1.4" stroke-linecap="round"/>'
            ),
        },
        {
            "label": "FOLLOWING",
            "sub": "Builders &amp; Designers" if not profile.is_preview else "Syncing via GraphQL",
            "value": format_stat(profile.following),
            "accent": "#f472b6",
            "accent2": "#f9a8d4",
            "tint": "#4a044e",
            "icon": (
                '<path d="M 12 19.2 L 5.6 12.9 C 3.6 11 3.6 7.8 5.6 5.9 '
                'C 7.5 4.1 10.4 4.3 12 6.5 C 13.6 4.3 16.5 4.1 18.4 5.9 '
                'C 20.4 7.8 20.4 11 18.4 12.9 Z" fill="none" stroke="#f472b6" '
                'stroke-width="1.6" stroke-linejoin="round"/>'
            ),
        },
        {
            "label": "CONTRIBUTIONS",
            "sub": "Last 52 Weeks" if not profile.is_preview else "Syncing via GraphQL",
            "value": format_stat(profile.total_contributions),
            "accent": "#34d399",
            "accent2": "#6ee7b7",
            "tint": "#064e3b",
            "icon": (
                '<rect x="4" y="4" width="6.5" height="6.5" rx="1.6" fill="#065f46" stroke="#34d399" stroke-width="1.2"/>'
                '<rect x="13.5" y="4" width="6.5" height="6.5" rx="1.6" fill="#34d399"/>'
                '<rect x="4" y="13.5" width="6.5" height="6.5" rx="1.6" fill="#10b981"/>'
                '<rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.6" fill="#6ee7b7"/>'
            ),
        },
    ]

    card_w = 208
    card_h = 90
    gap = 14
    start_x = 23
    start_y = 44

    card_defs = []
    card_markup = []
    for idx, c in enumerate(cards):
        x = start_x + idx * (card_w + gap)
        delay = f"{idx * 0.55:.2f}s"
        card_defs.append(
            f'<linearGradient id="stBorder{idx}" x1="0%" y1="0%" x2="100%" y2="100%">'
            f'<stop offset="0%" stop-color="{c["accent"]}" stop-opacity="0.78"/>'
            f'<stop offset="100%" stop-color="{c["accent2"]}" stop-opacity="0.22"/>'
            f'</linearGradient>'
            f'<radialGradient id="stGlow{idx}" cx="14%" cy="14%" r="72%">'
            f'<stop offset="0%" stop-color="{c["accent"]}" stop-opacity="0.18"/>'
            f'<stop offset="100%" stop-color="#0f172a" stop-opacity="0"/>'
            f'</radialGradient>'
        )

        # Shorter font slightly if huge number (e.g., 10,000+)
        val_len = len(c["value"])
        val_size = 29 if val_len <= 6 else 24

        card_markup.append(f"""
    <g transform="translate({x}, {start_y})">
      <rect x="0" y="0" width="{card_w}" height="{card_h}" rx="15" fill="#0f172a" fill-opacity="0.82"/>
      <rect x="0" y="0" width="{card_w}" height="{card_h}" rx="15" fill="url(#stGlow{idx})"/>
      <rect x="0" y="0" width="{card_w}" height="{card_h}" rx="15" fill="none" stroke="url(#stBorder{idx})" stroke-width="1.25">
        <animate attributeName="stroke-opacity" values="0.7;1;0.7" dur="3.8s" begin="{delay}" repeatCount="indefinite"/>
      </rect>
      <!-- Top accent pill dot -->
      <circle cx="{card_w - 16}" cy="16" r="2.8" fill="{c['accent']}">
        <animate attributeName="opacity" values="1;0.35;1" dur="2.6s" begin="{delay}" repeatCount="indefinite"/>
      </circle>
      <!-- Icon container -->
      <rect x="14" y="14" width="34" height="34" rx="10" fill="{c['tint']}" fill-opacity="0.62" stroke="{c['accent']}" stroke-opacity="0.45" stroke-width="0.9"/>
      <g transform="translate(19, 19)">
        {c['icon']}
      </g>
      <!-- Metric label -->
      <text x="58" y="27" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" font-weight="700" letter-spacing="0.9" fill="{c['accent2']}">{c['label']}</text>
      <!-- Primary count -->
      <text x="58" y="57" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Inter, Roboto, sans-serif" font-size="{val_size}" font-weight="800" fill="#f8fafc">{html.escape(c['value'])}</text>
      <!-- Sub-caption -->
      <text x="15" y="77" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.2" fill="#64748b">{c['sub']}</text>
    </g>""")

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 156" width="920" height="156" role="img" aria-label="GitHub Profile Statistics for {handle}">
  <defs>
    <linearGradient id="stBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#070b14"/>
      <stop offset="100%" stop-color="#0d0b1e"/>
    </linearGradient>
    <linearGradient id="stFrame" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.48"/>
      <stop offset="50%" stop-color="#334155" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="#a78bfa" stop-opacity="0.48"/>
    </linearGradient>
    <pattern id="stDots" x="0" y="0" width="22" height="22" patternUnits="userSpaceOnUse">
      <circle cx="1" cy="1" r="0.8" fill="#64748b" fill-opacity="0.18"/>
    </pattern>
    <clipPath id="stClip">
      <rect x="8" y="8" width="904" height="140" rx="20"/>
    </clipPath>
    {''.join(card_defs)}
  </defs>

  <g clip-path="url(#stClip)">
    <rect x="8" y="8" width="904" height="140" fill="url(#stBg)"/>
    <rect x="8" y="8" width="904" height="140" fill="url(#stDots)"/>

    <!-- Header bar -->
    <g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10">
      <path d="M 28 21 L 32 25 L 28 29 L 24 25 Z" fill="none" stroke="#22d3ee" stroke-width="1.3"/>
      <text x="40" y="28.5" fill="#e2e8f0" font-weight="700" letter-spacing="1.2">GITHUB METRICS • {handle}</text>
      <text x="894" y="28.5" text-anchor="end" fill="#64748b" font-size="9.2">{meta_text}</text>
    </g>
    {''.join(card_markup)}
  </g>
  <rect x="8" y="8" width="904" height="140" rx="20" fill="none" stroke="url(#stFrame)" stroke-width="1.3"/>
</svg>
"""


def compute_streaks(weeks: List[List[DayCell]]) -> Tuple[int, int]:
    """Compute (longest_streak, current_streak) from the 52-week calendar."""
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
            # Allow today to have 0 commits without breaking streak immediately
            if current == 0 and d.date == dt.date.today().isoformat():
                continue
            break
    return longest, current


def build_serpentine_path(cols: int = 52, rows: int = 7) -> List[Tuple[int, int]]:
    """Return a continuous horizontal boustrophedon path visiting every cell."""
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


def _build_ghost_svg(
    color: str,
    x_vals: str,
    y_vals: str,
    kt_str: str,
    opacity_vals: str,
    opacity_kt: str,
    dur: str,
    bob_delay: str,
) -> str:
    """Create a cute neon arcade ghost animated along the grid path."""
    return f"""
      <g opacity="0">
        <animate attributeName="opacity" values="{opacity_vals}" keyTimes="{opacity_kt}" dur="{dur}" repeatCount="indefinite"/>
        <animateTransform attributeName="transform" type="translate" values="{';'.join(f'{xv},{yv}' for xv, yv in zip(x_vals.split(';'), y_vals.split(';')))}" keyTimes="{kt_str}" dur="{dur}" repeatCount="indefinite"/>
        <g>
          <animateTransform attributeName="transform" type="translate" values="0,-0.8;0,0.8;0,-0.8" dur="0.48s" begin="{bob_delay}" repeatCount="indefinite"/>
          <!-- Ghost body -->
          <path d="M -6.2 5.6 L -6.2 -1.0 A 6.2 6.2 0 0 1 6.2 -1.0 L 6.2 5.6 L 4.1 3.7 L 2.0 5.6 L 0 3.7 L -2.0 5.6 L -4.1 3.7 Z" fill="{color}"/>
          <!-- Gloss highlight -->
          <path d="M -3.8 -3.6 A 4.2 4.2 0 0 1 2.2 -5.0" fill="none" stroke="#ffffff" stroke-opacity="0.45" stroke-width="1" stroke-linecap="round"/>
          <!-- Eyes -->
          <ellipse cx="-2.1" cy="-1.2" rx="1.6" ry="2.0" fill="#ffffff"/>
          <ellipse cx="2.3" cy="-1.2" rx="1.6" ry="2.0" fill="#ffffff"/>
          <circle cx="-1.5" cy="-1.0" r="0.95" fill="#0f172a"/>
          <circle cx="2.9" cy="-1.0" r="0.95" fill="#0f172a"/>
        </g>
      </g>"""


def render_pacman_svg(profile: ProfileData) -> str:
    """Render assets/pacman.svg — animated 52-week CONTRIBUTION MAZE."""
    cols = 52
    rows = 7
    grid_x = 60.0
    grid_y = 82.0
    pitch_x = 16.0
    pitch_y = 16.5
    cell_size = 12.4

    dur_sec = 38
    dur = f"{dur_sec}s"
    active_frac = 0.89  # Pac-Man traverses grid over 0..0.89, board respawns cleanly 0.91..0.98

    def cell_center(col: int, row: int) -> Tuple[float, float]:
        return (
            grid_x + col * pitch_x + cell_size / 2.0,
            grid_y + row * pitch_y + cell_size / 2.0,
        )

    path = build_serpentine_path(cols, rows)
    total_steps = len(path)
    step_lookup = {pos: idx for idx, pos in enumerate(path)}

    # Month labels derived from first day of each week column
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
                f'<text x="{mx:.1f}" y="72" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
                f'font-size="9" fill="#64748b">{MONTH_NAMES[m - 1]}</text>'
            )
            last_month = m
            last_col_placed = col

    # Grid tiles (empty base tiles + animated green contribution tiles on top)
    base_tiles: List[str] = []
    commit_tiles: List[str] = []
    active_cells = 0

    for col in range(cols):
        for row in range(rows):
            day = profile.weeks[col][row]
            x = grid_x + col * pitch_x
            y = grid_y + row * pitch_y

            # Always draw dark empty maze tile underneath so eaten cells remain clean slots
            base_tiles.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell_size}" height="{cell_size}" '
                f'rx="2.8" fill="{LEVEL_COLORS[0]}" stroke="{LEVEL_STROKES[0]}" stroke-width="0.6"/>'
            )

            if day.level > 0:
                active_cells += 1
                step_idx = step_lookup[(col, row)]
                t_eat = (step_idx / (total_steps - 1)) * active_frac
                # Guarantee strictly increasing keyTimes inside [0, 1]
                t_eat = max(0.0020, min(0.8960, t_eat))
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
                    f'rx="2.8" fill="{fill}" stroke="{stroke}" stroke-width="0.55">'
                    f'<title>{html.escape(title_txt)}</title>'
                    f'<animate attributeName="opacity" values="1;1;0.08;0.08;1;1" '
                    f'keyTimes="0;{_fmt_num(t_before)};{_fmt_num(t_eat)};{_fmt_num(t_respawn_start)};{_fmt_num(t_respawn_end)};1" '
                    f'dur="{dur}" repeatCount="indefinite"/>'
                    f'</rect>'
                )

    # Sample full path positions for Pac-Man (exact 1:1 with serpentine grid cells)
    pac_pts = [cell_center(c, r) for c, r in path]
    pac_key_times = [
        (i / (total_steps - 1)) * active_frac for i in range(total_steps)
    ]
    # Add hold frame at end of active run + reset frame at 1.0
    pac_pts_ext = pac_pts + [pac_pts[-1], pac_pts[0]]
    pac_kt_ext = pac_key_times + [0.91, 1.0]

    pac_translate_vals = ";".join(f"{x:.1f},{y:.1f}" for x, y in pac_pts_ext)
    pac_kt_str = ";".join(_fmt_num(t) for t in pac_kt_ext)

    # Direction transforms (use scale(-1,1) when going left so eye stays on top!)
    dir_changes: List[Tuple[float, str]] = []
    prev_dir = ""
    for i in range(len(path) - 1):
        c1, r1 = path[i]
        c2, r2 = path[i + 1]
        if c2 > c1:
            d = "rotate(0)"
        elif c2 < c1:
            d = "scale(-1 1)"
        elif r2 > r1:
            d = "rotate(90)"
        else:
            d = "rotate(-90)"
        if d != prev_dir:
            dir_changes.append((pac_key_times[i], d))
            prev_dir = d

    # Build discrete heading transform keyframes
    rot_kt_parts = []
    rot_val_parts = []
    for t, d in dir_changes:
        rot_kt_parts.append(_fmt_num(t))
        rot_val_parts.append(d)
    if rot_kt_parts and rot_kt_parts[-1] != "1":
        rot_kt_parts.append("1")
        rot_val_parts.append(rot_val_parts[-1])

    # Build heading animations using nested discrete transform (only rotate vs scale cleanly)
    # To guarantee universal SVG compatibility across Chrome/Safari/Firefox/GitHub camo,
    # encode heading via scale/rotate with matching transform string in discrete animateTransform:
    # Actually simplest 100%-safe SMIL approach: two mutually exclusive groups (right/down/left)!
    # Let's use clean `rotate(0|90|180)` + eye swap OR simply symmetric Pac-Man with top eye
    # hidden only during left? Better: discrete `opacity` toggling between Right-facing Pac-Man
    # (row even), Left-facing Pac-Man (row odd), and Down-facing transition! Zero matrix quirks!
    right_vis_kt: List[str] = []
    right_vis_val: List[str] = []
    left_vis_kt: List[str] = []
    left_vis_val: List[str] = []
    down_vis_kt: List[str] = []
    down_vis_val: List[str] = []

    def _state_for(i: int) -> str:
        if i >= len(path) - 1:
            return "right"
        c1, r1 = path[i]
        c2, r2 = path[i + 1]
        if r2 > r1:
            return "down"
        if c2 < c1:
            return "left"
        return "right"

    prev_st = ""
    for i in range(total_steps):
        st = _state_for(i)
        if st != prev_st:
            t_s = _fmt_num(pac_key_times[i])
            right_vis_kt.append(t_s)
            right_vis_val.append("1" if st == "right" else "0")
            left_vis_kt.append(t_s)
            left_vis_val.append("1" if st == "left" else "0")
            down_vis_kt.append(t_s)
            down_vis_val.append("1" if st == "down" else "0")
            prev_st = st

    for kt_l, val_l in (
        (right_vis_kt, right_vis_val),
        (left_vis_kt, left_vis_val),
        (down_vis_kt, down_vis_val),
    ):
        kt_l.append("1")
        val_l.append(val_l[-1])

    # Build 3 trailing ghosts along the exact same serpentine path
    ghost_specs = [
        ("#ff4d6d", 4, "0s"),     # Blinky (neon coral)
        ("#f472b6", 7, "0.16s"),  # Pinky (neon pink)
        ("#38bdf8", 10, "0.32s"), # Inky (neon cyan)
    ]

    ghosts_markup: List[str] = []
    for color, lag, bob_delay in ghost_specs:
        gx_list: List[str] = []
        gy_list: List[str] = []
        for i in range(total_steps):
            src_i = max(0, i - lag)
            px, py = pac_pts[src_i]
            gx_list.append(f"{px:.1f}")
            gy_list.append(f"{py:.1f}")
        # Hold then return to start
        gx_list.extend([gx_list[-1], f"{pac_pts[0][0]:.1f}"])
        gy_list.extend([gy_list[-1], f"{pac_pts[0][1]:.1f}"])

        t_emerge = max(0.004, ((lag) / (total_steps - 1)) * active_frac)
        t_emerge_prev = max(0.001, t_emerge - 0.002)
        op_kt = f"0;{_fmt_num(t_emerge_prev)};{_fmt_num(t_emerge)};0.895;0.92;1"
        op_val = "0;0;1;1;0;0"

        ghosts_markup.append(
            _build_ghost_svg(
                color=color,
                x_vals=";".join(gx_list),
                y_vals=";".join(gy_list),
                kt_str=pac_kt_str,
                opacity_vals=op_val,
                opacity_kt=op_kt,
                dur=dur,
                bob_delay=bob_delay,
            )
        )

    # Pac-Man opacity fades cleanly during board respawn
    pac_op_kt = "0;0.895;0.92;0.98;0.995;1"
    pac_op_val = "1;1;0;0;1;1"

    # HUD copy
    longest, current = compute_streaks(profile.weeks)
    if profile.is_preview:
        hud_badge = "PREVIEW GRID"
        footer_left = "SAMPLE PATTERN • RUN GITHUB ACTION TO SYNC REAL 52-WEEK COMMITS"
    else:
        total = profile.total_contributions or 0
        hud_badge = f"{total:,} COMMITS"
        footer_left = (
            f"LIVE • {active_cells} active days • Longest streak {longest}d • Current {current}d"
        )

    # Legend squares
    legend_rects = []
    for i in range(5):
        lx = 798 + i * 15
        legend_rects.append(
            f'<rect x="{lx}" y="220.5" width="11" height="11" rx="2.4" '
            f'fill="{LEVEL_COLORS[i]}" stroke="{LEVEL_STROKES[i]}" stroke-width="0.6"/>'
        )

    # Pac-Man animated chomp path (facing right, radius 7.1)
    mouth_open = "M 0 0 L 5.6 -4.4 A 7.1 7.1 0 1 0 5.6 4.4 Z"
    mouth_mid = "M 0 0 L 6.8 -2.1 A 7.1 7.1 0 1 0 6.8 2.1 Z"
    mouth_shut = "M 0 0 L 7.1 -0.15 A 7.1 7.1 0 1 0 7.1 0.15 Z"
    chomp_vals = f"{mouth_open};{mouth_mid};{mouth_shut};{mouth_mid};{mouth_open}"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 256" width="920" height="256" role="img" aria-label="Contribution Maze — animated Pac-Man eating 52-week GitHub commits">
  <defs>
    <linearGradient id="pmBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#060913"/>
      <stop offset="55%" stop-color="#0a1020"/>
      <stop offset="100%" stop-color="#0d0b1e"/>
    </linearGradient>
    <linearGradient id="pmFrame" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.54"/>
      <stop offset="50%" stop-color="#334155" stop-opacity="0.45"/>
      <stop offset="100%" stop-color="#a78bfa" stop-opacity="0.54"/>
    </linearGradient>
    <linearGradient id="pmTitleGrad" x1="0%" y1="0%" x2="100%" y2="0%">
      <stop offset="0%" stop-color="#22d3ee"/>
      <stop offset="52%" stop-color="#a78bfa"/>
      <stop offset="100%" stop-color="#34d399"/>
    </linearGradient>
    <radialGradient id="pmGlow" cx="50%" cy="0%" r="70%">
      <stop offset="0%" stop-color="#22d3ee" stop-opacity="0.1"/>
      <stop offset="100%" stop-color="#060913" stop-opacity="0"/>
    </radialGradient>
    <pattern id="pmDots" x="0" y="0" width="22" height="22" patternUnits="userSpaceOnUse">
      <circle cx="1" cy="1" r="0.8" fill="#64748b" fill-opacity="0.16"/>
    </pattern>
    <filter id="pacGlow" x="-60%" y="-60%" width="220%" height="220%">
      <feGaussianBlur stdDeviation="2.2" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
    <clipPath id="pmClip">
      <rect x="8" y="8" width="904" height="240" rx="20"/>
    </clipPath>
  </defs>

  <g clip-path="url(#pmClip)">
    <rect x="8" y="8" width="904" height="240" fill="url(#pmBg)"/>
    <rect x="8" y="8" width="904" height="240" fill="url(#pmGlow)"/>
    <rect x="8" y="8" width="904" height="240" fill="url(#pmDots)"/>

    <!-- Arcade HUD Header -->
    <g transform="translate(28, 22)">
      <!-- Mini Pac-Man icon -->
      <path d="M 9 11 L 16.5 6 A 9 9 0 1 0 16.5 16 Z" fill="#facc15"/>
      <circle cx="10.5" cy="5.8" r="1.2" fill="#060913"/>
      <text x="27" y="15.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="13.5" font-weight="800" letter-spacing="1.8" fill="url(#pmTitleGrad)">CONTRIBUTION MAZE</text>
      <text x="216" y="14.5" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.5" fill="#64748b">• 52 WEEKS</text>

      <!-- Mini ghost status icons -->
      <g transform="translate(556, 4)">
        <path d="M 0 11 L 0 5 A 4.8 4.8 0 0 1 9.6 5 L 9.6 11 L 7.6 9.5 L 4.8 11 L 2 9.5 Z" fill="#ff4d6d"/>
        <circle cx="3.1" cy="5" r="1.2" fill="#fff"/><circle cx="6.5" cy="5" r="1.2" fill="#fff"/>
        <path d="M 15 11 L 15 5 A 4.8 4.8 0 0 1 24.6 5 L 24.6 11 L 22.6 9.5 L 19.8 11 L 17 9.5 Z" fill="#f472b6"/>
        <circle cx="18.1" cy="5" r="1.2" fill="#fff"/><circle cx="21.5" cy="5" r="1.2" fill="#fff"/>
        <path d="M 30 11 L 30 5 A 4.8 4.8 0 0 1 39.6 5 L 39.6 11 L 37.6 9.5 L 34.8 11 L 32 9.5 Z" fill="#38bdf8"/>
        <circle cx="33.1" cy="5" r="1.2" fill="#fff"/><circle cx="36.5" cy="5" r="1.2" fill="#fff"/>
      </g>

      <!-- Commits badge -->
      <rect x="610" y="1" width="106" height="20" rx="10" fill="#0f172a" stroke="#22d3ee" stroke-opacity="0.45" stroke-width="0.9"/>
      <text x="663" y="14.2" text-anchor="middle" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.2" font-weight="700" fill="#67e8f9">{html.escape(hud_badge)}</text>

      <!-- Synced run progress bar -->
      <g transform="translate(728, 7)">
        <rect x="0" y="0" width="136" height="8" rx="4" fill="#1e293b"/>
        <rect x="0" y="0" width="0" height="8" rx="4" fill="url(#pmTitleGrad)">
          <animate attributeName="width" values="0;136;136;0;0" keyTimes="0;0.89;0.92;0.98;1" dur="{dur}" repeatCount="indefinite"/>
        </rect>
      </g>
    </g>

    <!-- Maze inner glass frame -->
    <rect x="22" y="54" width="876" height="154" rx="14" fill="#060a14" fill-opacity="0.72" stroke="#1e293b" stroke-width="1"/>

    <!-- Month labels -->
    <g>{''.join(month_labels)}</g>

    <!-- Weekday labels -->
    <g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="8.8" fill="#64748b">
      <text x="31" y="108.5">Mon</text>
      <text x="31" y="141.5">Wed</text>
      <text x="31" y="174.5">Fri</text>
    </g>

    <!-- Empty maze base grid -->
    <g>{''.join(base_tiles)}</g>

    <!-- Live contribution cells (eaten as Pac-Man passes) -->
    <g>{''.join(commit_tiles)}</g>

    <!-- 3 Chasing Ghosts -->
    <g>{''.join(ghosts_markup)}</g>

    <!-- Pac-Man Player -->
    <g filter="url(#pacGlow)">
      <animate attributeName="opacity" values="{pac_op_val}" keyTimes="{pac_op_kt}" dur="{dur}" repeatCount="indefinite"/>
      <animateTransform attributeName="transform" type="translate" values="{pac_translate_vals}" keyTimes="{pac_kt_str}" dur="{dur}" repeatCount="indefinite"/>
      <!-- Right-facing -->
      <g opacity="1">
        <animate attributeName="opacity" values="{';'.join(right_vis_val)}" keyTimes="{';'.join(right_vis_kt)}" calcMode="discrete" dur="{dur}" repeatCount="indefinite"/>
        <path d="{mouth_open}" fill="#facc15">
          <animate attributeName="d" values="{chomp_vals}" dur="0.26s" repeatCount="indefinite"/>
        </path>
        <circle cx="1.2" cy="-3.4" r="1.05" fill="#060913"/>
      </g>
      <!-- Left-facing -->
      <g opacity="0" transform="scale(-1 1)">
        <animate attributeName="opacity" values="{';'.join(left_vis_val)}" keyTimes="{';'.join(left_vis_kt)}" calcMode="discrete" dur="{dur}" repeatCount="indefinite"/>
        <path d="{mouth_open}" fill="#facc15">
          <animate attributeName="d" values="{chomp_vals}" dur="0.26s" repeatCount="indefinite"/>
        </path>
        <circle cx="1.2" cy="-3.4" r="1.05" fill="#060913"/>
      </g>
      <!-- Down-facing transition -->
      <g opacity="0" transform="rotate(90)">
        <animate attributeName="opacity" values="{';'.join(down_vis_val)}" keyTimes="{';'.join(down_vis_kt)}" calcMode="discrete" dur="{dur}" repeatCount="indefinite"/>
        <path d="{mouth_open}" fill="#facc15">
          <animate attributeName="d" values="{chomp_vals}" dur="0.26s" repeatCount="indefinite"/>
        </path>
        <circle cx="1.2" cy="-3.4" r="1.05" fill="#060913"/>
      </g>
    </g>

    <!-- Footer status & legend -->
    <g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="9.2">
      <circle cx="32" cy="226" r="3" fill="{'#facc15' if profile.is_preview else '#34d399'}">
        <animate attributeName="opacity" values="1;0.4;1" dur="2.2s" repeatCount="indefinite"/>
      </circle>
      <text x="42" y="229.3" fill="#94a3b8">{html.escape(footer_left)}</text>
      <text x="790" y="229.3" text-anchor="end" fill="#64748b">Less</text>
      {''.join(legend_rects)}
      <text x="877" y="229.3" fill="#64748b">More</text>
    </g>
  </g>
  <rect x="8" y="8" width="904" height="240" rx="20" fill="none" stroke="url(#pmFrame)" stroke-width="1.35"/>
</svg>
"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate GitHub profile stats.svg and pacman.svg from GraphQL API."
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
        help="Generate starter preview SVGs without calling the GitHub GraphQL API.",
    )
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if args.preview:
        print(f"Generating starter preview SVGs for @{args.username}...")
        profile = build_preview_profile(args.username)
    else:
        if not token:
            print(
                "Error: GITHUB_TOKEN environment variable is required.\n"
                "Set GITHUB_TOKEN to fetch live data, or pass --preview to generate starter SVGs.",
                file=sys.stderr,
            )
            return 1
        print(f"Fetching GitHub GraphQL profile for @{args.username}...")
        profile = fetch_github_profile(args.username, token)

    stats_path = out_dir / "stats.svg"
    pacman_path = out_dir / "pacman.svg"

    stats_path.write_text(render_stats_svg(profile), encoding="utf-8")
    pacman_path.write_text(render_pacman_svg(profile), encoding="utf-8")

    print(f"Wrote {stats_path}")
    print(f"Wrote {pacman_path}")
    if not profile.is_preview:
        print(
            f"Summary: repos={profile.repositories}, followers={profile.followers}, "
            f"following={profile.following}, contributions={profile.total_contributions}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
