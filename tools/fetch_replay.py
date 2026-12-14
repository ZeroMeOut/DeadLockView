#!/usr/bin/env python3
"""Download a Deadlock replay by match ID.

match ID -> salts (Deadlock API) -> download .dem.bz2 -> decompress to data/demos/{match_id}.dem

Note: the file is named .dem.bz2 but newer replays are actually zstd-compressed; the format is
detected from the magic bytes. zstd needs Python 3.14+ or the `zstandard` package.

Usage:
    python tools/fetch_replay.py 152127157
    python tools/fetch_replay.py 152127157 --no-steam   # don't use the API's (rate-limited) Steam fallback
    python tools/fetch_replay.py 152127157 --force      # re-download even if the .dem exists
"""

from __future__ import annotations

import argparse
import bz2
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

API_BASE = "https://api.deadlock-api.com"
APP_ID = 1422450
USER_AGENT = "deadlock-replay-viewer/0.1"
CHUNK = 1 << 20  # 1 MiB

ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = ROOT / "data" / "demos"


class FetchError(Exception):
    pass


def _request(url: str, timeout: float = 60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=timeout)


def get_salts(match_id: int, use_steam: bool = True) -> dict:
    url = f"{API_BASE}/v1/matches/{match_id}/salts"
    if not use_steam:
        url += "?disable_steam=true"
    try:
        with _request(url) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        if e.code == 429:
            raise FetchError(
                "Rate limited by the Deadlock API (the Steam fallback allows ~3 requests/hour per IP). "
                "Try again later."
            ) from e
        raise FetchError(f"Salts request failed: HTTP {e.code}: {body}") from e
    except urllib.error.URLError as e:
        raise FetchError(f"Could not reach the Deadlock API: {e.reason}") from e


def demo_url_from_salts(match_id: int, salts: dict) -> str | None:
    if salts.get("demo_url"):
        return salts["demo_url"]
    cluster, salt = salts.get("cluster_id"), salts.get("replay_salt")
    if cluster is not None and salt is not None:
        return f"http://replay{cluster}.valve.net/{APP_ID}/{match_id}_{salt}.dem.bz2"
    return None


BZ2_MAGIC = b"BZh"
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"


def _zstd_factory():
    """Return a callable creating a zstd decompressor with the bz2-style API (decompress/eof/unused_data)."""
    try:
        from compression import zstd  # Python 3.14+

        return zstd.ZstdDecompressor
    except ImportError:
        pass
    try:
        import zstandard  # pip/uv: zstandard

        return lambda: zstandard.ZstdDecompressor().decompressobj()
    except ImportError:
        raise FetchError(
            "This replay is zstd-compressed. Use Python 3.14+ or install zstandard (`uv add zstandard`)."
        ) from None


def _decompressor_for(magic: bytes):
    if magic.startswith(BZ2_MAGIC):
        return bz2.BZ2Decompressor
    if magic.startswith(ZSTD_MAGIC):
        return _zstd_factory()
    raise FetchError(f"Unknown replay file format (first bytes: {magic.hex()}).")


def download_and_decompress(url: str, dest: Path) -> None:
    """Stream the compressed demo and decompress on the fly into dest (atomic via .part file)."""
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        resp = _request(url, timeout=120)
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            raise FetchError(
                f"Replay not available (HTTP {e.code}). It has probably expired on Valve's servers."
            ) from e
        raise FetchError(f"Download failed: HTTP {e.code}") from e
    except urllib.error.URLError as e:
        raise FetchError(f"Download failed: {e.reason}") from e

    total = int(resp.headers.get("Content-Length") or 0)
    done = 0
    new_decomp = None
    decomp = None
    in_stream = False
    try:
        with resp, open(part, "wb") as out:
            while chunk := resp.read(CHUNK):
                if new_decomp is None:
                    # Despite the .bz2 name, Valve serves zstd for newer replays: sniff the magic bytes.
                    new_decomp = _decompressor_for(chunk[:4])
                    decomp = new_decomp()
                done += len(chunk)
                data = chunk
                while data:  # loop handles multi-stream/multi-frame files
                    out.write(decomp.decompress(data))
                    in_stream = not decomp.eof
                    if decomp.eof:
                        data = decomp.unused_data
                        decomp = new_decomp()
                    else:
                        data = b""
                _progress(done, total)
        print(file=sys.stderr)
        if in_stream or done == 0:
            raise FetchError("Download ended early (truncated compressed stream).")
        part.replace(dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def _progress(done: int, total: int) -> None:
    mb = done / 1e6
    if total:
        print(f"\r  {mb:7.1f} / {total / 1e6:.1f} MB ({100 * done / total:5.1f}%)", end="", file=sys.stderr)
    else:
        print(f"\r  {mb:7.1f} MB", end="", file=sys.stderr)


def fetch_replay(match_id: int, force: bool = False, use_steam: bool = True) -> Path:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    dest = DEMO_DIR / f"{match_id}.dem"
    if dest.exists() and not force:
        print(f"Already have {dest.relative_to(ROOT)} (use --force to re-download)")
        return dest

    print(f"Fetching salts for match {match_id}...")
    salts = get_salts(match_id, use_steam=use_steam)
    url = demo_url_from_salts(match_id, salts)
    if not url:
        raise FetchError(
            f"The Deadlock API has no replay salt for match {match_id}.\n"
            "Options:\n"
            "  - Retry without --no-steam (the API can ask Steam directly; ~3 requests/hour per IP)\n"
            "  - Run deadlock-api's public-ingest locally with your Steam account to submit salts\n"
            "  - In the game: Profile -> match -> Download Replay, then copy\n"
            f"    game/citadel/replays/{match_id}.dem to {dest.relative_to(ROOT)}"
        )

    print(f"Downloading {url}")
    download_and_decompress(url, dest)
    print(f"Saved {dest.relative_to(ROOT)} ({dest.stat().st_size / 1e6:.1f} MB)")
    return dest


def main() -> int:
    ap = argparse.ArgumentParser(description="Download a Deadlock replay (.dem) by match ID.")
    ap.add_argument("match_id", type=int)
    ap.add_argument("--force", action="store_true", help="re-download even if the file exists")
    ap.add_argument("--no-steam", action="store_true", help="don't let the API fall back to Steam for salts")
    args = ap.parse_args()
    try:
        fetch_replay(args.match_id, force=args.force, use_steam=not args.no_steam)
    except FetchError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
