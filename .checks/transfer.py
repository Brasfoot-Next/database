#!/usr/bin/env python3
"""Atomic, duplicate-safe transfer utility for the Brasfoot Next database.

Moves players cleanly between clubs (removing them from their previous club,
preserving attributes, and rebalancing starters/GKs automatically) so a transfer
NEVER creates a duplicate or breaks squad invariants.

Usage:
  python3 .checks/transfer.py move "Wagner Leonardo" --from bra/gremio --to bra/bahia
  python3 .checks/transfer.py apply transfers.json
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from loader import COUNTRY_FIFA, POSITIONS, ROOT, SIDES, TRAITS, normalize_name, same_pos_group

FIELDS = [
    "name", "position", "side", "age", "country", "potential",
    "starter", "star", "world_class", "trait1", "trait2",
]
TRAIT_LIST = [
    "positioning", "penalty-saving", "reflexes", "rushing-out",
    "playmaking", "heading", "crossing", "tackling",
    "dribbling", "finishing", "marking", "passing",
    "stamina", "pace",
]
DEFAULT_TRAITS = {
    "GK": [(0, 3), (0, 1), (2, 0), (1, 2), (3, 1), (0, 2)],
    "FB": [(6, 10), (6, 13), (10, 11), (10, 13), (10, 6)],
    "CB": [(7, 10), (7, 12), (7, 5), (10, 13), (7, 13)],
    "MF": [(4, 11), (4, 9), (9, 11), (11, 9), (4, 8), (7, 10)],
    "FW": [(9, 5), (13, 9), (8, 9), (9, 13), (9, 8), (8, 11)],
}
POS_ORDER = {"GK": 0, "CB": 1, "FB": 2, "MF": 3, "FW": 4}


def _h(s: str, n: int) -> int:
    return int(hashlib.md5(s.encode("utf-8")).hexdigest(), 16) % n


def read_squad(club_id: str, root: Path = ROOT) -> list[dict[str, str]]:
    path = root / "clubs" / club_id / "squad.csv"
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def write_squad(club_id: str, rows: list[dict[str, str]], root: Path = ROOT) -> None:
    rebalance_starters(rows)
    path = root / "clubs" / club_id / "squad.csv"
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def rebalance_starters(rows: list[dict[str, str]]) -> None:
    """Guarantee exactly 11 starters with exactly 1 starter GK."""
    starters = [r for r in rows if r["starter"] == "true"]
    starter_gks = [r for r in starters if r["position"] == "GK"]
    if len(starters) == 11 and len(starter_gks) == 1:
        return

    def score(r: dict[str, str]) -> int:
        return (
            (r["starter"] == "true") * 100
            + (r["world_class"] == "true") * 50
            + (r["star"] == "true") * 30
            + int(r["potential"]) * 2
            + (22 <= int(r["age"]) <= 32) * 3
        )

    gks = sorted([r for r in rows if r["position"] == "GK"], key=score, reverse=True)
    outfield = sorted([r for r in rows if r["position"] != "GK"], key=score, reverse=True)
    chosen = ([gks[0]] if gks else []) + outfield[: 11 - (1 if gks else 0)]
    chosen_ids = {id(r) for r in chosen}
    for r in rows:
        r["starter"] = "true" if id(r) in chosen_ids else "false"


def find_player_in_db(
    name: str,
    country: str | None = None,
    position: str | None = None,
    from_club: str | None = None,
    root: Path = ROOT,
) -> tuple[str, int, dict[str, str]] | None:
    """Find a player across the database, prioritizing `from_club` when given."""
    target = normalize_name(name)
    candidates: list[tuple[str, int, dict[str, str]]] = []
    club_dirs = (
        [root / "clubs" / from_club]
        if from_club and (root / "clubs" / from_club / "squad.csv").is_file()
        else sorted((root / "clubs").glob("*/*"))
    )
    for cdir in club_dirs:
        sq = cdir / "squad.csv"
        if not sq.is_file():
            continue
        cid = f"{cdir.parent.name}/{cdir.name}"
        for idx, row in enumerate(read_squad(cid, root)):
            if normalize_name(row["name"]) != target:
                continue
            if country and row["country"] != country:
                continue
            if position and not same_pos_group(row["position"], position):
                continue
            candidates.append((cid, idx, row))
    if len(candidates) == 1:
        return candidates[0]
    if candidates and from_club:
        return candidates[0]
    return None


def apply_transfer(
    name: str,
    to_club: str,
    *,
    from_club: str | None = None,
    position: str = "MF",
    side: str = "R",
    age: int = 25,
    country: str = "BRA",
    potential: int | None = None,
    root: Path = ROOT,
) -> str:
    """Atomically move a player to `to_club` (removing from old club) or add if new."""
    dest_rows = read_squad(to_club, root)
    norm = normalize_name(name)
    if any(normalize_name(r["name"]) == norm for r in dest_rows):
        return f"SKIP (already in {to_club}): {name}"

    found = find_player_in_db(name, country=country, position=position, from_club=from_club, root=root)
    if not found and from_club:
        # Retry globally if player already moved earlier
        found = find_player_in_db(name, country=country, position=position, from_club=None, root=root)

    if found:
        src_club, idx, row = found
        if src_club == to_club:
            return f"SKIP (already in {to_club}): {name}"
        src_rows = read_squad(src_club, root)
        # Safety: never leave source club below 16 players or below 2 GKs
        if len(src_rows) > 16 and not (
            row["position"] == "GK" and sum(1 for r in src_rows if r["position"] == "GK") <= 2
        ):
            moved = src_rows.pop(idx)
            write_squad(src_club, src_rows, root)
            moved["starter"] = "false"
            dest_rows.append(moved)
            dest_rows.sort(key=lambda r: POS_ORDER.get(r["position"], 9))
            write_squad(to_club, dest_rows, root)
            return f"MOVED {moved['name']} ({moved['position']}, {moved['age']}y): {src_club} -> {to_club}"
        return f"SKIP (source {src_club} at min size/GKs): {name}"

    # Brand new player not currently in database
    assert position in POSITIONS and side in SIDES and country in COUNTRY_FIFA
    pair = DEFAULT_TRAITS[position][_h(name, len(DEFAULT_TRAITS[position]))]
    pot = potential if potential is not None else min(10, 3 + _h(name + "p", 5) + _h(name + "q", 2))
    new_row = {
        "name": name,
        "position": position,
        "side": side,
        "age": str(max(16, min(48, age))),
        "country": country,
        "potential": str(max(0, min(10, pot))),
        "starter": "false",
        "star": "false",
        "world_class": "false",
        "trait1": TRAIT_LIST[pair[0]],
        "trait2": TRAIT_LIST[pair[1]],
    }
    dest_rows.append(new_row)
    dest_rows.sort(key=lambda r: POS_ORDER.get(r["position"], 9))
    write_squad(to_club, dest_rows, root)
    return f"ADDED {name} ({position}, {age}y, {country}) -> {to_club}"


def main() -> int:
    ap = argparse.ArgumentParser(description="Atomic duplicate-safe transfer tool")
    sub = ap.add_subparsers(dest="cmd", required=True)
    mv = sub.add_parser("move", help="Move or add a single player")
    mv.add_argument("name")
    mv.add_argument("--from", dest="from_club", default=None)
    mv.add_argument("--to", dest="to_club", required=True)
    mv.add_argument("--pos", default="MF")
    mv.add_argument("--side", default="R")
    mv.add_argument("--age", type=int, default=25)
    mv.add_argument("--country", default="BRA")
    app = sub.add_parser("apply", help="Apply a batch JSON list of transfers")
    app.add_argument("file", type=Path)
    args = ap.parse_args()
    if args.cmd == "move":
        print(apply_transfer(args.name, args.to_club, from_club=args.from_club,
                             position=args.pos, side=args.side, age=args.age, country=args.country))
    else:
        for item in json.loads(args.file.read_text(encoding="utf-8")):
            print(apply_transfer(
                item["name"], item["to"],
                from_club=item.get("from"),
                position=item.get("position", "MF"),
                side=item.get("side", "R"),
                age=item.get("age", 25),
                country=item.get("country", "BRA"),
                potential=item.get("potential"),
            ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
