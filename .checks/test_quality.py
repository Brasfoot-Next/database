"""Data quality, visual assets, coaches, stadiums, squad invariants, and league checks."""

from __future__ import annotations

import unittest
from collections import Counter

from loader import (
    BRAZIL_STATES,
    COLOR_RE,
    COUNTRY_FIFA,
    POSITIONS,
    SIDES,
    SLUG_RE,
    TRAITS,
    WIKIMARKUP_RE,
    check_png,
    is_generic_coach,
    is_generic_stadium,
    load_database,
)


class TestDatabaseQuality(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db = load_database()

    def test_every_club_has_valid_crest_and_kit(self) -> None:
        violations: list[str] = []
        for cid, club in self.db.clubs.items():
            ok_crest, msg_crest = check_png(club.folder / "crest.png")
            if not ok_crest:
                violations.append(f"{cid}/crest.png: {msg_crest}")
            ok_kit, msg_kit = check_png(club.folder / "kit.png")
            if not ok_kit:
                violations.append(f"{cid}/kit.png: {msg_kit}")
            for extra in ("kit2.png", "kit3.png"):
                p = club.folder / extra
                if p.exists():
                    ok, msg = check_png(p)
                    if not ok:
                        violations.append(f"{cid}/{extra}: {msg}")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} invalid or missing club images:\n" + "\n".join(violations[:30]),
        )

    def test_no_generic_or_malformed_coaches(self) -> None:
        violations: list[str] = []
        for cid, club in self.db.clubs.items():
            coach = club.data.get("coach", {})
            reason = is_generic_coach(coach.get("name", ""))
            if reason:
                violations.append(f"{cid}: {reason}")
            cc = coach.get("country", "")
            if cc not in COUNTRY_FIFA:
                violations.append(f"{cid}: unknown coach country {cc!r}")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} generic or malformed coaches:\n" + "\n".join(violations[:30]),
        )

    def test_no_generic_or_malformed_stadiums(self) -> None:
        violations: list[str] = []
        for cid, club in self.db.clubs.items():
            stadium = club.data.get("stadium", {})
            reason = is_generic_stadium(stadium.get("name", ""))
            if reason:
                violations.append(f"{cid}: {reason}")
            cap = stadium.get("capacity", 0)
            if not (1000 <= cap <= 120000):
                violations.append(f"{cid}: stadium capacity {cap} outside 1000..120000")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} generic or malformed stadiums:\n" + "\n".join(violations[:30]),
        )

    def test_club_metadata_and_rivals(self) -> None:
        violations: list[str] = []
        for cid, club in self.db.clubs.items():
            d = club.data
            if not SLUG_RE.match(club.slug):
                violations.append(f"{cid}: bad slug {club.slug!r}")
            name = (d.get("name") or "").strip()
            if not name or WIKIMARKUP_RE.search(name):
                violations.append(f"{cid}: invalid club name {name!r}")
            country = d.get("country", "")
            if country not in COUNTRY_FIFA:
                violations.append(f"{cid}: unknown country {country!r}")
            elif country.lower() != club.country_folder:
                violations.append(f"{cid}: country {country} != folder {club.country_folder}")
            state = d.get("state")
            if country == "BRA":
                if state not in BRAZIL_STATES:
                    violations.append(f"{cid}: Brazilian club missing/invalid state {state!r}")
            elif state is not None:
                violations.append(f"{cid}: non-Brazilian club has state {state!r}")
            level = d.get("level", 0)
            if not (1 <= level <= 25):
                violations.append(f"{cid}: level {level} outside 1..25")
            colors = d.get("colors", [])
            if len(colors) != 2 or not all(COLOR_RE.match(c) for c in colors):
                violations.append(f"{cid}: invalid colors {colors!r}")
            elif colors[0].lower() == colors[1].lower():
                violations.append(f"{cid}: identical primary/secondary colors {colors!r}")
            for rival in d.get("rivals", []):
                if rival == cid:
                    violations.append(f"{cid}: self-rivalry")
                elif rival not in self.db.clubs:
                    violations.append(f"{cid}: unknown rival {rival!r}")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} club metadata issues:\n" + "\n".join(violations[:30]),
        )

    def test_squad_invariants(self) -> None:
        violations: list[str] = []
        for cid, club in self.db.clubs.items():
            sq = club.squad
            if not (16 <= len(sq) <= 48):
                violations.append(f"{cid}: squad size {len(sq)} outside 16..48")
                continue
            starters = [p for p in sq if p.starter]
            if len(starters) != 11:
                violations.append(f"{cid}: has {len(starters)} starters (expected 11)")
            gks = [p for p in sq if p.position == "GK"]
            starter_gks = [p for p in starters if p.position == "GK"]
            if len(gks) < 2:
                violations.append(f"{cid}: only {len(gks)} goalkeeper(s) (need >= 2)")
            if len(starter_gks) != 1:
                violations.append(f"{cid}: has {len(starter_gks)} starter GK(s) (expected 1)")
            empty_count = sum(1 for p in sq if not p.name)
            if empty_count > 0:
                if cid.startswith("bra/"):
                    violations.append(f"{cid}: Brazilian club has {empty_count} empty player names")
                elif cid not in self.db.allowlist.empty_name_clubs:
                    violations.append(
                        f"{cid}: has {empty_count} empty player names (not in known_empty_name_clubs)"
                    )
            for p in sq:
                self._check_player_fields(p, is_youth=False, out=violations)
            for p in club.youth:
                self._check_player_fields(p, is_youth=True, out=violations)
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} squad invariant violations:\n" + "\n".join(violations[:30]),
        )

    def _check_player_fields(self, p, is_youth: bool, out: list[str]) -> None:
        loc = f"{p.club_id}/{p.source}:{p.line}"
        if p.name and WIKIMARKUP_RE.search(p.name):
            out.append(f"{loc}: wikimarkup in player name {p.name!r}")
        if p.position not in POSITIONS:
            out.append(f"{loc}: invalid position {p.position!r}")
        if p.side not in SIDES:
            out.append(f"{loc}: invalid side {p.side!r}")
        min_age, max_age = (16, 20) if is_youth else (16, 48)
        if not (min_age <= p.age <= max_age):
            out.append(f"{loc}: age {p.age} outside {min_age}..{max_age}")
        if p.country not in COUNTRY_FIFA:
            out.append(f"{loc}: unknown country {p.country!r}")
        if not (0 <= p.potential <= 10):
            out.append(f"{loc}: potential {p.potential} outside 0..10")
        if p.world_class and not p.star:
            out.append(f"{loc}: world_class=true requires star=true")
        for t in (p.trait1, p.trait2):
            if t and t not in TRAITS:
                out.append(f"{loc}: invalid trait {t!r}")

    def test_leagues_have_enough_clubs(self) -> None:
        counts = Counter(c.data["country"] for c in self.db.clubs.values())
        violations: list[str] = []
        for stem, lg in self.db.leagues.items():
            country = lg["country"]
            needed = sum(d["teams"] for d in lg.get("divisions", []))
            have = counts[country]
            if have < needed:
                violations.append(f"leagues/{stem}.toml ({country}): needs {needed} clubs, only {have} present")
        self.assertEqual(
            violations,
            [],
            f"Found {len(violations)} league club-count mismatches:\n" + "\n".join(violations),
        )


if __name__ == "__main__":
    unittest.main()
