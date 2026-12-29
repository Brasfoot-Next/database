"""Multi-pass entity-resolution tests ensuring ZERO duplicate players, clubs, or coaches."""

from __future__ import annotations

import unittest
from collections import defaultdict

from loader import (
    PlayerEntry,
    is_fuzzy_name_variant,
    load_database,
    normalize_name,
    same_pos_group,
)


def _format_player(p: PlayerEntry) -> str:
    return f"{p.name} ({p.club_id}/{p.source}:{p.line}, {p.country}, {p.age}y, {p.position})"


class TestDuplicates(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db = load_database()

    def _is_allowed_player_pair(self, a: PlayerEntry, b: PlayerEntry) -> bool:
        pair = frozenset({a.club_id, b.club_id})
        if (a.norm_name, pair) in self.db.allowlist.player_pairs:
            return True
        if (b.norm_name, pair) in self.db.allowlist.player_pairs:
            return True
        return False

    def test_no_duplicate_club_names_per_country(self) -> None:
        by_key: dict[tuple[str, str], list[str]] = defaultdict(list)
        for cid, club in self.db.clubs.items():
            key = (club.data["country"], normalize_name(club.data["name"]))
            by_key[key].append(cid)
        dups = {k: v for k, v in by_key.items() if len(v) > 1}
        self.assertEqual(dups, {}, f"Duplicate club names within the same country: {dups}")

    def test_no_duplicate_players_within_same_club(self) -> None:
        """No player may appear twice in the same club (squad, youth, or both)."""
        violations: list[str] = []
        for cid, club in self.db.clubs.items():
            seen: dict[str, list[PlayerEntry]] = defaultdict(list)
            for p in (*club.squad, *club.youth):
                if p.norm_name:
                    seen[p.norm_name].append(p)
            for norm, entries in seen.items():
                if len(entries) > 1 and (norm, cid) not in self.db.allowlist.in_club_players:
                    violations.append(f"{cid}: " + " vs ".join(_format_player(e) for e in entries))
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} within-club duplicate players:\n" + "\n".join(violations[:30]),
        )

    def test_no_exact_duplicate_players_across_clubs(self) -> None:
        """Pass 1 (strict): same normalized name + same country + exact same age."""
        by_key: dict[tuple[str, str, int], list[PlayerEntry]] = defaultdict(list)
        for p in self.db.all_players(include_youth=True):
            if p.norm_name:
                by_key[(p.norm_name, p.country, p.age)].append(p)
        violations: list[str] = []
        for entries in by_key.values():
            if len(entries) < 2:
                continue
            for i in range(len(entries)):
                for j in range(i + 1, len(entries)):
                    a, b = entries[i], entries[j]
                    if a.club_id == b.club_id or self._is_allowed_player_pair(a, b):
                        continue
                    violations.append(f"{_format_player(a)}  <->  {_format_player(b)}")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} exact duplicate players across clubs:\n" + "\n".join(violations[:30]),
        )

    def test_no_close_age_same_position_duplicate_players(self) -> None:
        """Pass 2 (scrape-drift / transfer lag): same norm name + country + position group + age diff <= 2."""
        by_key: dict[tuple[str, str], list[PlayerEntry]] = defaultdict(list)
        for p in self.db.all_players(include_youth=False):
            if p.norm_name:
                by_key[(p.norm_name, p.country)].append(p)
        violations: list[str] = []
        for entries in by_key.values():
            if len(entries) < 2:
                continue
            for i in range(len(entries)):
                for j in range(i + 1, len(entries)):
                    a, b = entries[i], entries[j]
                    if a.club_id == b.club_id or self._is_allowed_player_pair(a, b):
                        continue
                    if abs(a.age - b.age) <= 2 and same_pos_group(a.position, b.position):
                        violations.append(f"{_format_player(a)}  <->  {_format_player(b)}")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} close-age same-position duplicate players:\n" + "\n".join(violations[:30]),
        )

    def test_no_youth_duplicating_senior_squad_players(self) -> None:
        """Pass 3: no youth.csv player should duplicate a player already in any senior squad.csv."""
        senior_by_key: dict[tuple[str, str], list[PlayerEntry]] = defaultdict(list)
        for p in self.db.all_players(include_youth=False):
            if p.norm_name:
                senior_by_key[(p.norm_name, p.country)].append(p)
        violations: list[str] = []
        for club in self.db.clubs.values():
            for yp in club.youth:
                if not yp.norm_name:
                    continue
                for sp in senior_by_key.get((yp.norm_name, yp.country), ()):
                    if self._is_allowed_player_pair(yp, sp):
                        continue
                    if yp.club_id == sp.club_id and (yp.norm_name, yp.club_id) in self.db.allowlist.in_club_players:
                        continue
                    violations.append(f"{_format_player(yp)}  <->  {_format_player(sp)}")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} youth-vs-squad duplicates:\n" + "\n".join(violations[:30]),
        )

    def test_no_fuzzy_spelling_duplicate_players(self) -> None:
        """Pass 4 (blocking + fuzzy): catches spelling/transliteration/nickname variants across clubs."""
        blocks: dict[tuple[str, str, str], list[PlayerEntry]] = defaultdict(list)
        for p in self.db.all_players(include_youth=False):
            parts = p.norm_name.split()
            if len(parts) >= 2 and len(parts[-1]) >= 4:
                blocks[(p.country, parts[0][0], parts[-1])].append(p)
        violations: list[str] = []
        for entries in blocks.values():
            if len(entries) < 2:
                continue
            for i in range(len(entries)):
                for j in range(i + 1, len(entries)):
                    a, b = entries[i], entries[j]
                    if a.club_id == b.club_id or self._is_allowed_player_pair(a, b):
                        continue
                    if (
                        abs(a.age - b.age) <= 1
                        and same_pos_group(a.position, b.position)
                        and is_fuzzy_name_variant(a.norm_name, b.norm_name)
                    ):
                        violations.append(f"{_format_player(a)}  <->  {_format_player(b)}")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} fuzzy spelling duplicate players:\n" + "\n".join(violations[:30]),
        )

    def test_no_duplicate_coaches(self) -> None:
        """One coach cannot manage two clubs simultaneously (unless verified homonyms)."""
        by_name: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for cid, club in self.db.clubs.items():
            raw = club.data["coach"]["name"]
            norm = normalize_name(raw)
            if norm:
                by_name[norm].append((cid, raw))
        violations: list[str] = []
        for norm, entries in by_name.items():
            if len(entries) < 2:
                continue
            for i in range(len(entries)):
                for j in range(i + 1, len(entries)):
                    pair = frozenset({entries[i][0], entries[j][0]})
                    if (norm, pair) not in self.db.allowlist.coach_pairs:
                        violations.append(
                            f"{entries[i][1]} ({entries[i][0]})  <->  {entries[j][1]} ({entries[j][0]})"
                        )
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} duplicate coaches:\n" + "\n".join(violations[:30]),
        )


if __name__ == "__main__":
    unittest.main()
