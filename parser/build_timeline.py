#!/usr/bin/env python3
"""Build a compact viewer timeline from a Deadlock .dem replay.

Usage:
    python parser/build_timeline.py data/demos/152127157.dem
    python parser/build_timeline.py data/demos/152127157.dem --hz 16 --out data/timelines/x.json

Output (data/timelines/{match_id}.json), format version 1:

    header    match/map/version info, tick rate, sample rate, start/end ticks, winner
    teams     {"2": "Hidden King", "3": "Archmother"}
    players   list; events and tracks refer to players by their index ("p") in this list
    samples   "ticks": shared tick axis (every Nth tick)
              "tracks": one object per player, same order as players, each field an array
                        aligned with "ticks". null = no sample (pawn didn't exist) -> don't draw.
                        x/y/z: game units (inches, Source 2 Z-up), rounded to int
                        yaw: degrees 0..360, pitch: degrees -180..180 (negative = looking up)
                        hp, max_hp: ints; alive: 0/1
    events    kills, abilities, items, objectives, mid_boss, rift, urn, flex_slots, chat
              every event has "t" = demo tick

Times are demo ticks. Seconds = tick / tick_rate. Match clock = (tick - game_start_tick) / tick_rate.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import boon
import polars as pl

FORMAT_VERSION = 1
ROOT = Path(__file__).resolve().parent.parent
TIMELINE_DIR = ROOT / "data" / "timelines"


# --- Demo header (game version isn't exposed by Boon) -------------------------------------------


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        shift += 7
        if b < 0x80:
            return result, i


def read_file_header(path: Path) -> dict[int, int | str]:
    """Decode the first message (CDemoFileHeader) into {field_number: value} for varint/string fields."""
    with open(path, "rb") as f:
        if f.read(8) != b"PBDEMS2\0":
            raise ValueError(f"{path} is not a Source 2 demo")
        f.read(8)  # file info offset + spare
        head = f.read(64)
        cmd, i = _varint(head, 0)
        _tick, i = _varint(head, i)
        size, i = _varint(head, i)
        if cmd & ~64 != 1:  # DEM_FileHeader (bit 64 = compressed flag)
            raise ValueError("first demo message is not a file header")
        f.seek(16 + i)
        data = f.read(size)

    fields: dict[int, int | str] = {}
    i = 0
    while i < len(data):
        key, i = _varint(data, i)
        num, wire = key >> 3, key & 7
        if wire == 0:
            fields[num], i = _varint(data, i)
        elif wire == 2:
            n, i = _varint(data, i)
            raw = data[i : i + n]
            i += n
            fields[num] = raw.decode("utf-8", errors="replace")
        else:  # not used by this message; stop rather than misparse
            break
    return fields


def game_version_from_header(fields: dict[int, int | str]) -> int | None:
    game_dir = str(fields.get(6, ""))  # e.g. /opt/srcds/deadlock/citadel_v6909/citadel
    m = re.search(r"citadel_v(\d+)", game_dir)
    return int(m.group(1)) if m else None


# --- Helpers ------------------------------------------------------------------------------------


def _round_list(series: pl.Series, ndigits: int | None = None) -> list:
    series = series.cast(pl.Float64)  # float32 -> float64 first, or 216.9 prints as 216.89999389648438
    if ndigits is None:
        return series.round(0).cast(pl.Int32, strict=False).to_list()
    return series.round(ndigits).to_list()


def _safe_names(fn) -> dict:
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - names are nice-to-have (need boon-data download)
        print(f"warning: could not load names via {fn.__name__}: {e}", file=sys.stderr)
        return {}


# --- Build --------------------------------------------------------------------------------------


def build_timeline(demo_path: Path, hz: int = 16) -> dict:
    demo = boon.Demo(str(demo_path), preload=False)
    header_fields = read_file_header(demo_path)

    tick_rate = demo.tick_rate
    every = max(1, round(tick_rate / hz))

    hero_names = _safe_names(boon.hero_names)
    ability_names = _safe_names(boon.ability_names)
    display_names = _safe_names(boon.ability_display_names)

    def ability_label(ability_id: int) -> dict:
        internal = ability_names.get(ability_id)
        return {"id": ability_id, "name": internal, "label": display_names.get(internal) if internal else None}

    # Players (stable order: team, then lane, then hero id)
    players_df = demo.players.sort("team_num", "start_lane", "hero_id")
    players = []
    hero_to_p: dict[int, int] = {}
    steam_to_p: dict[int, int] = {}
    for idx, row in enumerate(players_df.iter_rows(named=True)):
        players.append(
            {
                "p": idx,
                "steam_id": str(row["steam_id"]),  # string: u64 doesn't fit in a JS number
                "name": row["player_name"],
                "hero_id": row["hero_id"],
                "hero": hero_names.get(row["hero_id"]),
                "team": row["team_num"],
                "lane": row["start_lane"],
            }
        )
        hero_to_p[row["hero_id"]] = idx
        steam_to_p[row["steam_id"]] = idx

    def p_of(hero_id: int | None) -> int | None:
        return hero_to_p.get(hero_id) if hero_id else None

    # Per-player position tracks on a shared tick axis
    pt = demo.snapshots("player_ticks", every=every)
    ticks = pt["tick"].unique().sort()
    tick_frame = pl.DataFrame({"tick": ticks})
    pt = pt.with_columns(
        pitch_signed=((pl.col("pitch") + 180.0) % 360.0) - 180.0,
        p=pl.col("steam_id").replace_strict(steam_to_p, default=None, return_dtype=pl.Int32),
    )
    tracks = []
    for idx in range(len(players)):
        rows = tick_frame.join(pt.filter(pl.col("p") == idx), on="tick", how="left").sort("tick")
        tracks.append(
            {
                "x": _round_list(rows["x"]),
                "y": _round_list(rows["y"]),
                "z": _round_list(rows["z"]),
                "yaw": _round_list(rows["yaw"], 1),
                "pitch": _round_list(rows["pitch_signed"], 1),
                "hp": rows["health"].to_list(),
                "max_hp": rows["max_health"].to_list(),
                "alive": rows["is_alive"].cast(pl.Int8).to_list(),
            }
        )

    # Events
    kills = [
        {
            "t": r["tick"],
            "victim": p_of(r["victim_hero_id"]),
            "attacker": p_of(r["attacker_hero_id"]),
            "assisters": [p_of(h) for h in r["assister_hero_ids"]],
        }
        for r in demo.kills.sort("tick").iter_rows(named=True)
    ]
    abilities = [
        {"t": r["tick"], "p": p_of(r["hero_id"]), "name": r["ability"], "label": display_names.get(r["ability"])}
        for r in demo.abilities.sort("tick").iter_rows(named=True)
    ]
    items = [
        {"t": r["tick"], "p": steam_to_p.get(r["steam_id"], p_of(r["hero_id"])), "change": r["change"]}
        | {"item": ability_label(r["ability_id"])}
        for r in demo.item_purchases.sort("tick").iter_rows(named=True)
    ]

    obj = demo.objectives.sort("tick")
    objective_list = (
        obj.group_by("entity_id", "entity_serial")
        .agg(
            pl.col("objective_type").first().alias("type"),
            pl.col("team_num").first().alias("team"),
            pl.col("lane").first(),
            pl.col("x").first(),
            pl.col("y").first(),
            pl.col("z").first(),
            pl.col("max_health").first(),
            pl.col("tick").min().alias("first_tick"),
        )
        .sort("type", "team", "lane", "first_tick")
    )
    obj_key = {}
    objectives_static = []
    for i, r in enumerate(objective_list.iter_rows(named=True)):
        obj_key[(r["entity_id"], r["entity_serial"])] = i
        objectives_static.append(
            {
                "o": i,
                "type": r["type"],
                "team": r["team"],
                "lane": r["lane"],
                "pos": [round(r["x"]), round(r["y"]), round(r["z"])],
                "max_hp": r["max_health"],
            }
        )
    objective_changes = [
        {"t": r["tick"], "o": obj_key[(r["entity_id"], r["entity_serial"])], "hp": r["health"], "max_hp": r["max_health"], "phase": r["phase"]}
        for r in obj.iter_rows(named=True)
    ]

    def rows(df: pl.DataFrame) -> list[dict]:
        return df.sort("tick").rename({"tick": "t"}).to_dicts()

    urn = [
        {"t": r["tick"], "event": r["event"], "p": p_of(r["hero_id"]), "team": r["team_num"], "pos": [round(r["x"]), round(r["y"]), round(r["z"])]}
        for r in demo.urn.sort("tick").iter_rows(named=True)
    ]
    chat = [
        {"t": r["tick"], "p": p_of(r["hero_id"]), "type": r["chat_type"], "text": r["text"]}
        for r in demo.chat.sort("tick").iter_rows(named=True)
    ]
    rift = demo.rift.sort("rift_num").to_dicts()

    paused = demo.world_ticks.filter(pl.col("is_paused"))["tick"]

    header = {
        "format_version": FORMAT_VERSION,
        "match_id": demo.match_id,
        "map": demo.map_name,
        "game_version": game_version_from_header(header_fields),
        "build": demo.build,
        "game_mode": demo.game_mode,
        "tick_rate": tick_rate,
        "total_ticks": demo.total_ticks,
        "game_start_tick": demo.game_start_tick,
        "game_over_tick": demo.game_over_tick,
        "duration_s": demo.regulation_seconds,
        "duration_clock": demo.regulation_clock_time,
        "winning_team": demo.winning_team_num,
        "sample_every_ticks": every,
        "sample_hz": tick_rate / every,
        "paused_ticks": paused.len(),
        "boon_version": boon.__version__,
        "coords": "Source 2 world units (inches), Z-up",
    }

    return {
        "header": header,
        "teams": {str(k): v for k, v in boon.team_names().items() if k in (2, 3)},
        "players": players,
        "objectives": objectives_static,
        "samples": {"ticks": ticks.to_list(), "tracks": tracks},
        "events": {
            "kills": kills,
            "abilities": abilities,
            "items": items,
            "objectives": objective_changes,
            "mid_boss": rows(demo.mid_boss),
            "rift": rift,
            "urn": urn,
            "flex_slots": rows(demo.flex_slots),
            "chat": chat,
        },
    }


def print_check(tl: dict) -> None:
    """Print a scoreboard to compare against the in-game / API scoreboard."""
    h = tl["header"]
    print(f"match {h['match_id']}  map {h['map']}  game v{h['game_version']}  duration {h['duration_clock']}  winner team {h['winning_team']}")
    k = {p["p"]: 0 for p in tl["players"]}
    d = dict(k)
    a = dict(k)
    for e in tl["events"]["kills"]:
        if e["attacker"] is not None:
            k[e["attacker"]] += 1
        if e["victim"] is not None:
            d[e["victim"]] += 1
        for x in e["assisters"]:
            if x is not None:
                a[x] += 1
    team_kills = {}
    for p in tl["players"]:
        team_kills[p["team"]] = team_kills.get(p["team"], 0) + k[p["p"]]
        print(f"  team {p['team']}  {p['hero'] or p['hero_id']:<10} {k[p['p']]:>2}/{d[p['p']]:>2}/{a[p['p']]:>2}  {p['name']}")
    print("  kills by team:", team_kills)


def write_timeline(demo: Path, out: Path | None = None, hz: int = 16) -> tuple[Path, dict]:
    """Build the timeline for a demo and write it. Returns (path, timeline)."""
    t0 = time.time()
    tl = build_timeline(demo, hz=hz)
    out = out or TIMELINE_DIR / f"{tl['header']['match_id'] or demo.stem}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(tl, separators=(",", ":"), ensure_ascii=False))
    print(f"Wrote {out} ({out.stat().st_size / 1e6:.1f} MB) in {time.time() - t0:.1f}s")
    return out, tl


def main() -> int:
    ap = argparse.ArgumentParser(description="Build a viewer timeline JSON from a .dem replay.")
    ap.add_argument("demo", type=Path)
    ap.add_argument("--hz", type=int, default=16, help="position sample rate (default 16)")
    ap.add_argument("--out", type=Path, help="output path (default data/timelines/{match_id}.json)")
    args = ap.parse_args()

    _, tl = write_timeline(args.demo, args.out, args.hz)
    print_check(tl)
    return 0


if __name__ == "__main__":
    sys.exit(main())
