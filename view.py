#!/usr/bin/env python3
"""One command from replay to the 2D viewer.

    uv run view.py data/demos/152127157.dem     # a local .dem file
    uv run view.py 152127157                    # a match ID (downloads the replay if needed)
    uv run view.py 152127157 --phone            # also reachable from your phone on the same Wi-Fi

Steps (each one is skipped when its output already exists):
    1. Replay     match ID -> data/demos/{id}.dem               (tools/fetch_replay.py)
    2. Timeline   .dem -> data/timelines/{id}.json              (parser/build_timeline.py)
    3. Minimap    game version -> assets/web/minimap/{version}/ (tools/fetch_minimap.py)
    4. Viewer     npm install (first time) + Vite dev server, opens the browser at this match
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "parser")]

import fetch_minimap  # noqa: E402
import fetch_replay  # noqa: E402

DEMOS = ROOT / "data" / "demos"
TIMELINES = ROOT / "data" / "timelines"
MINIMAPS = ROOT / "assets" / "web" / "minimap"
WEB = ROOT / "web"


def step(n: int, title: str) -> None:
    print(f"\n[{n}/4] {title}")


def resolve_demo(arg: str, use_steam: bool) -> Path:
    path = Path(arg).expanduser()
    if path.suffix == ".dem" or path.exists():
        if not path.is_file():
            sys.exit(f"Error: {path} not found")
        print(f"Using {path}")
        return path.resolve()
    if not arg.isdigit():
        sys.exit(f"Error: {arg!r} is neither a .dem file nor a match ID")
    try:
        return fetch_replay.fetch_replay(int(arg), use_steam=use_steam)
    except fetch_replay.FetchError as e:
        sys.exit(f"Error: {e}")


def existing_header(path: Path, demo: Path) -> dict | None:
    """Header of an existing timeline if it's newer than the demo and has the current format."""
    import build_timeline

    if not path.exists() or path.stat().st_mtime < demo.stat().st_mtime:
        return None
    try:
        header = json.loads(path.read_text(encoding="utf-8"))["header"]
    except (ValueError, KeyError):
        return None
    return header if header.get("format_version") == build_timeline.FORMAT_VERSION else None


def ensure_timeline(demo: Path, rebuild: bool) -> tuple[int, int | None]:
    """Returns (match_id, game_version)."""
    import build_timeline

    guess = TIMELINES / f"{demo.stem}.json"
    header = None if rebuild else existing_header(guess, demo)
    if header:
        print(f"Already have {guess.relative_to(ROOT)} (use --rebuild to parse again)")
    else:
        print(f"Parsing {demo.name} (takes ~15 s)...")
        out, tl = build_timeline.write_timeline(demo)
        header = tl["header"]
        build_timeline.print_check(tl)
    if not header.get("match_id"):
        sys.exit("Error: this replay has no match ID; can't open it in the viewer")
    return header["match_id"], header.get("game_version")


def ensure_minimap(version: int | None) -> None:
    have = sorted(int(p.name) for p in MINIMAPS.glob("*") if p.name.isdigit() and (p / "map.json").exists())
    if version is None:
        if have:
            print(f"Replay has no game version; using minimap v{have[-1]}")
            return
        print("Replay has no game version; downloading the latest minimap")
        version = fetch_minimap.latest_version()
    try:
        fetch_minimap.fetch_minimap(version)
    except Exception as e:  # noqa: BLE001 - viewer still works without a map image
        older = [v for v in have if v <= version]
        fallback = older[-1] if older else (have[0] if have else None)
        if fallback is None:
            print(f"Warning: couldn't download minimap v{version} ({e}); the viewer will show no map image")
        else:
            print(f"Warning: couldn't download minimap v{version} ({e}); the viewer will use v{fallback}")


def run_viewer(match_id: int, phone: bool, port: int) -> int:
    npm = shutil.which("npm")
    if not npm:
        sys.exit("Error: npm not found. Install Node.js, then run this again.")
    if not (WEB / "node_modules").exists():
        print("Installing web dependencies (first run)...")
        subprocess.run([npm, "install"], cwd=WEB, check=True)

    cmd = [npm, "exec", "--", "vite", "--port", str(port), "--open", f"/?match={match_id}"]
    if phone:
        cmd.append("--host")
        print("Phone: open the 'Network' URL below on the same Wi-Fi, then add ?match=" + str(match_id))
        print("       (if it doesn't load: sudo firewall-cmd --add-port=%d/tcp)" % port)
    print("Press Ctrl+C to stop.\n", flush=True)
    try:
        return subprocess.run(cmd, cwd=WEB).returncode
    except KeyboardInterrupt:
        return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Replay -> timeline -> minimap -> 2D viewer, in one go.")
    ap.add_argument("replay", help="path to a .dem file, or a match ID")
    ap.add_argument("--phone", action="store_true", help="make the viewer reachable on your local network")
    ap.add_argument("--port", type=int, default=5173)
    ap.add_argument("--rebuild", action="store_true", help="parse the replay again even if a timeline exists")
    ap.add_argument("--no-steam", action="store_true", help="don't let the API ask Steam for replay salts")
    ap.add_argument("--no-viewer", action="store_true", help="only prepare the data, don't start the viewer")
    args = ap.parse_args()

    step(1, "Replay")
    demo = resolve_demo(args.replay, use_steam=not args.no_steam)

    step(2, "Timeline")
    match_id, version = ensure_timeline(demo, args.rebuild)

    step(3, f"Minimap (game version {version})")
    ensure_minimap(version)

    step(4, "Viewer")
    if args.no_viewer:
        print(f"Skipped. Start it later with: uv run view.py {match_id}")
        return 0
    return run_viewer(match_id, args.phone, args.port)


if __name__ == "__main__":
    sys.exit(main())
