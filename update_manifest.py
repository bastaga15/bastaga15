#!/usr/bin/env python3
"""Update manifest.svg: QR code, date, and GitHub contribution stats.

- Injects a scannable vector QR code (pointing to QR_URL) into <g id="qr-code">.
- Fetches the last-12-months contribution count of GITHUB_USER via the GitHub
  GraphQL API (token read from the GH_TOKEN environment variable).
- Updates "DATE YYYY-MM-DD", "LOG #XXXX" and the "CONTRIBUTIONS (12M)" value.

Only depends on the pure-Python `qrcode` package (matrix mode, no Pillow).
If GH_TOKEN is not set, the stats are left untouched and only the QR code
and the date are refreshed.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import qrcode
from qrcode.constants import ERROR_CORRECT_M

SVG_PATH = Path(__file__).resolve().parent / "manifest.svg"
GITHUB_USER = "bastaga15"
QR_URL = "https://lectech.fr"
QR_SIZE = 100          # the QR code (border included) fits in a QR_SIZE x QR_SIZE square
QR_BORDER = 1          # quiet-zone modules inside the square (the white card adds more)
QR_COLOR = "#18181B"
GRAPHQL_URL = "https://api.github.com/graphql"

QR_GROUP_RE = re.compile(
    r'(<g id="qr-code" transform="translate\(305, 565\)">)(.*?)(\n[ \t]*</g>)',
    re.DOTALL,
)
DATE_RE = re.compile(r"DATE \d{4}-\d{2}-\d{2}")
LOG_RE = re.compile(r"LOG #\d+")
CONTRIBUTIONS_RE = re.compile(r"(CONTRIBUTIONS \(12M\)</text>\s*<text[^>]*>)[^<]*(</text>)")


# --------------------------------------------------------------------------- QR

def build_qr_rects(url: str) -> list[str]:
    """Return SVG <rect> elements for a QR code of `url`, scaled to QR_SIZE."""
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, border=QR_BORDER)
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()  # list[list[bool]], border included

    n = len(matrix)
    module = QR_SIZE / n
    fmt = lambda v: f"{v:.3f}".rstrip("0").rstrip(".")  # noqa: E731

    rects = []
    for y, row in enumerate(matrix):
        x = 0
        while x < n:
            if not row[x]:
                x += 1
                continue
            start = x
            while x < n and row[x]:
                x += 1
            # Merge horizontal runs of dark modules into a single rect.
            rects.append(
                f'<rect x="{fmt(start * module)}" y="{fmt(y * module)}" '
                f'width="{fmt((x - start) * module)}" height="{fmt(module)}" '
                f'fill="{QR_COLOR}" shape-rendering="crispEdges" />'
            )
    return rects


def inject_qr(svg: str, url: str) -> str:
    match = QR_GROUP_RE.search(svg)
    if not match:
        sys.exit('error: <g id="qr-code" transform="translate(305, 565)"> not found in manifest.svg')
    indent = "\n    "
    body = indent + indent.join(build_qr_rects(url))
    return svg[: match.start(2)] + body + svg[match.end(2):]


# ----------------------------------------------------------------------- GitHub

def fetch_contributions(user: str, token: str) -> int:
    now = datetime.now(timezone.utc)
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          contributionCalendar { totalContributions }
        }
      }
    }
    """
    payload = {
        "query": query,
        "variables": {
            "login": user,
            "from": (now - timedelta(days=365)).isoformat(timespec="seconds"),
            "to": now.isoformat(timespec="seconds"),
        },
    }
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "update-manifest-script",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)

    if data.get("errors"):
        sys.exit(f"error: GraphQL API returned errors: {data['errors']}")
    user_data = (data.get("data") or {}).get("user")
    if not user_data:
        sys.exit(f"error: user {user!r} not found")
    return int(user_data["contributionsCollection"]["contributionCalendar"]["totalContributions"])


# ------------------------------------------------------------------------- main

def sub_once(pattern: re.Pattern, repl, text: str, label: str) -> str:
    new_text, count = pattern.subn(repl, text, count=1)
    if count == 0:
        sys.exit(f"error: {label} not found in manifest.svg")
    return new_text


def main() -> None:
    svg = SVG_PATH.read_text(encoding="utf-8")
    original = svg

    svg = inject_qr(svg, QR_URL)

    today = datetime.now(timezone.utc).date().isoformat()
    svg = sub_once(DATE_RE, f"DATE {today}", svg, "DATE")

    token = os.environ.get("GH_TOKEN")
    if token:
        total = fetch_contributions(GITHUB_USER, token)
        svg = sub_once(LOG_RE, f"LOG #{total:04d}", svg, "LOG")
        svg = sub_once(CONTRIBUTIONS_RE, lambda m: f"{m.group(1)}{total}{m.group(2)}", svg, "CONTRIBUTIONS (12M)")
        print(f"contributions (12M) for {GITHUB_USER}: {total}")
    else:
        print("warning: GH_TOKEN not set, skipping contribution stats", file=sys.stderr)

    if svg != original:
        # newline="" keeps the file's existing line endings untouched.
        with SVG_PATH.open("w", encoding="utf-8", newline="") as f:
            f.write(svg)
        print("manifest.svg updated")
    else:
        print("manifest.svg unchanged")


if __name__ == "__main__":
    main()
