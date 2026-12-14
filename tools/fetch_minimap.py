#!/usr/bin/env python3
"""Download minimap metadata + images for a game version from the Deadlock API.

Saves to assets/web/minimap/{version}/ (gitignored: Valve art, keep private):
    map.json              radius, objective markers, zipline paths, entities, ...
    minimap.png           surface layer
    mid_tunnels.png, rat_tunnels.png, frame.png

Usage:
    python tools/fetch_minimap.py 6909            # a specific game version (see timeline header.game_version)
    python tools/fetch_minimap.py                 # latest version
    python tools/fetch_minimap.py --from-timeline data/timelines/152127157.json

World -> minimap pixel transform (verified on match 152127157: 98.4% of positions land on floor pixels):
    u = (x + radius) / (2 * radius) * width
    v = (radius - y) / (2 * radius) * height
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.deadlock-api.com"
USER_AGENT = "deadlock-replay-viewer/0.1"
ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "assets" / "web" / "minimap"
IMAGES = {"minimap": "minimap.png", "mid_tunnels": "mid_tunnels.png", "rat_tunnels": "rat_tunnels.png", "frame": "frame.png"}


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def latest_version() -> int:
    return max(json.loads(_get(f"{API}/v1/assets/client-versions")))


def fetch_minimap(version: int, force: bool = False) -> Path:
    dest = OUT_DIR / str(version)
    if (dest / "map.json").exists() and not force:
        print(f"Already have {dest.relative_to(ROOT)} (use --force to re-download)")
        return dest
    dest.mkdir(parents=True, exist_ok=True)

    meta = json.loads(_get(f"{API}/v1/assets/map?client_version={version}"))
    meta["client_version"] = version
    meta["local_images"] = {}
    for key, filename in IMAGES.items():
        url = meta.get("images", {}).get(key)
        if not url:
            continue
        (dest / filename).write_bytes(_get(url))
        meta["local_images"][key] = filename
        print(f"  {filename}")
    (dest / "map.json").write_text(json.dumps(meta))
    print(f"Saved {dest.relative_to(ROOT)} (radius {meta['radius']})")
    return dest


def main() -> int:
    ap = argparse.ArgumentParser(description="Download minimap data/images for a game version.")
    ap.add_argument("version", nargs="?", type=int)
    ap.add_argument("--from-timeline", type=Path, help="use header.game_version from a timeline JSON")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    version = args.version
    if args.from_timeline:
        version = json.loads(args.from_timeline.read_text())["header"]["game_version"]
    try:
        if version is None:
            version = latest_version()
        fetch_minimap(version, force=args.force)
    except urllib.error.URLError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
