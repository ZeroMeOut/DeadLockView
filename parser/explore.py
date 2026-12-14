#!/usr/bin/env python3
"""Explore what Boon can read from a demo: header, players, and every dataset's shape/columns.

Usage:
    python parser/explore.py data/demos/152127157.dem
    python parser/explore.py data/demos/152127157.dem --heavy   # also troopers/neutrals/ability_ticks (slow, big)
"""

from __future__ import annotations

import argparse
import time

import boon
import polars as pl

LIGHT = [
    "kills",
    "damage",
    "abilities",
    "ability_upgrades",
    "item_purchases",
    "objectives",
    "mid_boss",
    "rift",
    "flex_slots",
    "chat",
    "world_ticks",
    "breakables",
    "zipline_nodes",
    "zipline_changes",
    "urn",
]
HEAVY = ["troopers", "neutrals", "ability_ticks", "active_modifiers", "stat_modifier_events"]


def section(title: str) -> None:
    print(f"\n{'=' * 8} {title} {'=' * (60 - len(title))}")


def show(name: str, df: pl.DataFrame, rows: int = 3) -> None:
    print(f"\n--- {name}: {df.height:,} rows x {df.width} cols")
    print("columns:", ", ".join(f"{c}:{t}" for c, t in df.schema.items()))
    if df.height:
        print(df.head(rows))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("demo")
    ap.add_argument("--heavy", action="store_true")
    args = ap.parse_args()

    pl.Config.set_tbl_cols(12)
    pl.Config.set_fmt_str_lengths(40)

    t0 = time.time()
    demo = boon.Demo(args.demo, preload=False)

    section("Header")
    print(f"match_id={demo.match_id} map={demo.map_name} build={demo.build} game_mode={demo.game_mode}")
    print(f"tick_rate={demo.tick_rate} total_ticks={demo.total_ticks} total={demo.total_clock_time}")
    print(f"game_start_tick={demo.game_start_tick} game_over_tick={demo.game_over_tick}")
    print(f"regulation={demo.regulation_clock_time} winning_team={demo.winning_team_num}")
    print("teams:", boon.team_names())
    print("available datasets:", demo.available_datasets())

    section("Players")
    heroes = boon.hero_names()
    print(demo.players.with_columns(pl.col("hero_id").replace_strict(heroes, default="?").alias("hero")))

    section("Player ticks (sampled every 1 s)")
    pt = demo.snapshots("player_ticks", seconds=1.0)
    show("player_ticks @1s", pt)
    print(pt.select("x", "y", "z", "pitch", "yaw").describe())

    section("Events / light datasets")
    demo.load(*LIGHT)
    for name in LIGHT:
        try:
            show(name, getattr(demo, name))
        except Exception as e:  # noqa: BLE001 - exploration: report and continue
            print(f"\n--- {name}: ERROR {type(e).__name__}: {e}")

    if args.heavy:
        section("Heavy datasets")
        for name in HEAVY:
            t = time.time()
            try:
                show(name, getattr(demo, name))
            except Exception as e:  # noqa: BLE001
                print(f"\n--- {name}: ERROR {type(e).__name__}: {e}")
            print(f"({time.time() - t:.1f}s)")

    print(f"\nTotal time: {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
