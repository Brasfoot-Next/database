"""Loader, normalizer, and matching utilities for the NeoFoot database test suite.

Uses only the Python standard library so it runs cleanly anywhere (local dev and CI).
"""

from __future__ import annotations

import csv
import functools
import os
import re
import struct
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent.parent

COUNTRY_FIFA: frozenset[str] = frozenset({
    "AFG", "RSA", "ALB", "GER", "AND", "ANG", "AIA", "ATG", "CUW", "KSA",
    "ALG", "ARG", "ARM", "ARU", "AUS", "AUT", "AZE", "BAH", "BHR", "BAN",
    "BRB", "BEL", "BLZ", "BEN", "BER", "BLR", "BOL", "BIH", "BOT", "BRA",
    "BRU", "BUL", "BFA", "BDI", "BHU", "CPV", "CMR", "CAM", "CAN", "QAT",
    "KAZ", "CHA", "CHI", "CHN", "CYP", "TLS", "COL", "CGO", "PRK", "KOR",
    "CIV", "CRC", "CRO", "CUB", "DEN", "DJI", "DMA", "EGY", "SLV", "UAE",
    "ECU", "ERI", "SCO", "SVK", "SVN", "ESP", "EST", "ETH", "USA", "FIJ",
    "FIN", "PHI", "FRA", "GAB", "GAM", "GHA", "GEO", "GRN", "GRE", "GUA",
    "GUY", "GUI", "GNB", "EQG", "HAI", "NED", "HON", "HKG", "HUN", "YEM",
    "CAY", "COK", "FRO", "SOL", "VGB", "IND", "IDN", "ENG", "IRN", "IRQ",
    "IRL", "NIR", "ISL", "ISR", "ITA", "MNE", "JAM", "JPN", "JOR", "KEN",
    "KVX", "KUW", "LAO", "LES", "LVA", "LBN", "LBY", "LBR", "LIE", "LTU",
    "LUX", "MAC", "MKD", "MAD", "MAS", "MWI", "MDV", "MLI", "MLT", "MAR",
    "MTN", "MEX", "MYA", "MOZ", "MDA", "MCO", "MNG", "NAM", "NEP", "NCA",
    "NIG", "NGA", "NOR", "NZL", "OMA", "WAL", "PLE", "PAN", "PNG", "PAK",
    "PAR", "PER", "POL", "PUR", "POR", "KGZ", "CTA", "COD", "DOM", "CZE",
    "ROU", "RWA", "RUS", "SAM", "SMR", "LCA", "SKN", "STP", "VIN", "SEN",
    "SLE", "SRB", "SEY", "SGP", "SYR", "SOM", "SRI", "SWZ", "SDN", "SWE",
    "SUI", "SUR", "TJK", "THA", "TAH", "TPE", "TAN", "TOG", "TGA", "TRI",
    "TUN", "TKM", "TUR", "UKR", "UGA", "URU", "UZB", "VAN", "VEN", "VIE",
    "ZAM", "ZIM", "COM", "FSM", "MHL", "MRI", "NRU", "PLW", "KIR", "SSD",
    "TUV", "VIR", "MSR", "TCA", "ASA", "NCL", "GIB", "GLP", "GUM", "MTQ",
    "GUF", "BOE", "SMN", "SMA",
})

BRAZIL_STATES: frozenset[str] = frozenset({
    "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS",
    "MT", "PA", "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC",
    "SE", "SP", "TO",
})

POSITIONS: frozenset[str] = frozenset({"GK", "FB", "CB", "MF", "FW"})
SIDES: frozenset[str] = frozenset({"R", "L"})
TRAITS: frozenset[str] = frozenset({
    "positioning", "penalty-saving", "reflexes", "rushing-out",
    "playmaking", "heading", "crossing", "tackling",
    "dribbling", "finishing", "marking", "passing",
    "stamina", "pace",
})

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

# Extended Latin letters that NFKD does NOT decompose to ASCII base letters.
TRANSLIT_MAP = str.maketrans({
    "ł": "l", "Ł": "L",
    "ø": "o", "Ø": "O",
    "æ": "ae", "Æ": "AE",
    "œ": "oe", "Œ": "OE",
    "ß": "ss", "ẞ": "SS",
    "đ": "d", "Đ": "D",
    "ð": "d", "Ð": "D",
    "þ": "th", "Þ": "TH",
    "ı": "i", "İ": "I",
    "ħ": "h", "Ħ": "H",
    "ŧ": "t", "Ŧ": "T",
    "ŋ": "n", "Ŋ": "N",
})

GENERIC_COACH_RE = re.compile(
    r"(?:^|\b)("
    r"interino|interim|caretaker|vacant|tbd|unknown|none|n/a|sem tecnico|"
    r"sem treinador|treinador|tecnico|head coach|manager|provisorio|a\.i\."
    r")(?:\b|$)",
    re.I,
)

MALFORMED_COACH_RE = re.compile(r"[\(\)\[\]\{\}\d/\\|<>]")

GENERIC_STADIUM_EXACT: frozenset[str] = frozenset({
    "estadio municipal",
    "municipal",
    "stadium",
    "estadio",
    "arena",
    "campo",
    "campo municipal",
    "estadio da cidade",
    "city stadium",
    "municipal stadium",
    "unknown",
    "desconhecido",
    "tbd",
    "n a",
    "none",
    "sem estadio",
})

WIKIMARKUP_RE = re.compile(r"\[\[|\]\]|\{\{|\}\}|<ref|<br|</")


def normalize_name(text: str | None) -> str:
    """Transliterate extended Latin, strip diacritics, lowercase, collapse non-alphanumerics."""
    if not text:
        return ""
    s = text.translate(TRANSLIT_MAP)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def same_pos_group(pos_a: str, pos_b: str) -> bool:
    """True when two positions are the same or both defenders (CB/FB often drift across sources)."""
    return pos_a == pos_b or {pos_a, pos_b} == {"CB", "FB"}


def levenshtein(a: str, b: str) -> int:
    """Standard Levenshtein edit distance."""
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]


def is_fuzzy_name_variant(norm_a: str, norm_b: str) -> bool:
    """Detect spelling/transliteration/nickname/middle-name variants sharing surname + first initial.

    Examples caught:
      - "manuel obon" vs "manu obon"
      - "rafa bauza" vs "rafel bauza"
      - "mathias lugo" vs "matias lugo"
      - "montasser lahtimi" vs "montassir lahtimi"
      - "carlos coronel" vs "carlos miguel coronel" (strict token subset)
      - "j silva" vs "joao silva"
    Examples rejected:
      - "kim ju sung" vs "kim min sung" (conflicting middle tokens)
      - "pape yatma diop" vs "pape demba diop" (conflicting middle tokens)
      - "luan freitas" vs "lucas freitas"
    """
    if norm_a == norm_b:
        return False
    pa, pb = norm_a.split(), norm_b.split()
    if len(pa) < 2 or len(pb) < 2:
        return False
    if pa[-1] != pb[-1] or len(pa[-1]) < 4:
        return False
    fa, fb = pa[0], pb[0]
    if not fa or not fb or fa[0] != fb[0]:
        return False
    # Same first + last name: match only if one is a strict token subset (dropped middle name)
    if fa == fb:
        sa, sb = set(pa), set(pb)
        return sa < sb or sb < sa
    # Single-letter initial match ("j silva" vs "joao silva")
    if len(fa) == 1 or len(fb) == 1:
        return True
    # Prefix nickname match ("manu" vs "manuel")
    if len(min(fa, fb, key=len)) >= 4 and (fa.startswith(fb) or fb.startswith(fa)):
        return True
    # Close edit distance on first name (transliteration / typo / diminutive like rafa/rafel)
    if max(len(fa), len(fb)) >= 5 and levenshtein(fa, fb) <= 1:
        return True
    if len(os.path.commonprefix([fa, fb])) >= 3 and levenshtein(fa, fb) <= 2:
        return True
    if max(len(fa), len(fb)) >= 7 and levenshtein(fa, fb) <= 2:
        return True
    return False


def check_png(path: Path) -> tuple[bool, str]:
    """Validate PNG signature and IHDR dimensions without external libraries."""
    if not path.is_file():
        return False, "file missing"
    data = path.read_bytes()
    if len(data) < 24:
        return False, f"file too small ({len(data)} bytes)"
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return False, "invalid PNG signature"
    if data[12:16] != b"IHDR":
        return False, "missing IHDR chunk"
    width, height = struct.unpack(">II", data[16:24])
    if not (16 <= width <= 2048 and 16 <= height <= 2048):
        return False, f"suspicious dimensions {width}x{height}"
    return True, f"{width}x{height}"


def is_generic_coach(name: str) -> str | None:
    """Return a reason string if the coach name looks generic or malformed, else None."""
    s = (name or "").strip()
    if not s:
        return "empty coach name"
    if WIKIMARKUP_RE.search(s):
        return f"wikimarkup in coach name: {s!r}"
    if MALFORMED_COACH_RE.search(s):
        return f"malformed characters in coach name: {s!r}"
    norm = normalize_name(s)
    if GENERIC_COACH_RE.search(norm):
        return f"generic/interim coach name: {s!r}"
    return None


def is_generic_stadium(name: str) -> str | None:
    """Return a reason string if the stadium name looks generic or malformed, else None."""
    s = (name or "").strip()
    if not s:
        return "empty stadium name"
    if len(s) < 3:
        return f"stadium name too short: {s!r}"
    if WIKIMARKUP_RE.search(s) or re.search(r"[\[\]|]", s):
        return f"wikimarkup/brackets in stadium name: {s!r}"
    norm = normalize_name(s)
    if norm in GENERIC_STADIUM_EXACT:
        return f"generic stadium name: {s!r}"
    return None


@dataclass(frozen=True)
class PlayerEntry:
    club_id: str
    source: str  # "squad" or "youth"
    line: int
    name: str
    norm_name: str
    position: str
    side: str
    age: int
    country: str
    potential: int
    starter: bool
    star: bool
    world_class: bool
    trait1: str
    trait2: str


@dataclass(frozen=True)
class ClubEntry:
    club_id: str
    folder: Path
    country_folder: str
    slug: str
    data: dict
    squad: tuple[PlayerEntry, ...]
    youth: tuple[PlayerEntry, ...]


@dataclass(frozen=True)
class Allowlist:
    # Sets of frozenset({club_a, club_b}) keyed by normalized player name (or coach name)
    player_pairs: frozenset[tuple[str, frozenset[str]]]
    in_club_players: frozenset[tuple[str, str]]
    coach_pairs: frozenset[tuple[str, frozenset[str]]]
    empty_name_clubs: frozenset[str]


@dataclass(frozen=True)
class DatabaseSnapshot:
    manifest: dict
    clubs: dict[str, ClubEntry]
    leagues: dict[str, dict]
    state_leagues: dict[str, dict]
    allowlist: Allowlist

    def all_players(self, include_youth: bool = True) -> Iterable[PlayerEntry]:
        for club in self.clubs.values():
            yield from club.squad
            if include_youth:
                yield from club.youth


def _parse_players(path: Path, club_id: str, source: str) -> tuple[PlayerEntry, ...]:
    if not path.is_file():
        return ()
    out: list[PlayerEntry] = []
    with path.open("r", encoding="utf-8", newline="") as fh:
        for line_no, row in enumerate(csv.DictReader(fh), start=2):
            name = (row.get("name") or "").strip()
            out.append(
                PlayerEntry(
                    club_id=club_id,
                    source=source,
                    line=line_no,
                    name=name,
                    norm_name=normalize_name(name),
                    position=(row.get("position") or "").strip(),
                    side=(row.get("side") or "").strip(),
                    age=int((row.get("age") or "0").strip()),
                    country=(row.get("country") or "").strip(),
                    potential=int((row.get("potential") or "0").strip()),
                    starter=(row.get("starter") or "").strip().lower() == "true",
                    star=(row.get("star") or "").strip().lower() == "true",
                    world_class=(row.get("world_class") or "").strip().lower() == "true",
                    trait1=(row.get("trait1") or "").strip(),
                    trait2=(row.get("trait2") or "").strip(),
                )
            )
    return tuple(out)


def load_allowlist(path: Path | None = None) -> Allowlist:
    p = path or (ROOT / ".checks" / "homonyms.toml")
    if not p.is_file():
        return Allowlist(frozenset(), frozenset(), frozenset(), frozenset())
    raw = tomllib.loads(p.read_text(encoding="utf-8"))
    player_pairs: set[tuple[str, frozenset[str]]] = set()
    for entry in raw.get("player_homonyms", []):
        norm = normalize_name(entry["name"])
        clubs = entry["clubs"]
        for i in range(len(clubs)):
            for j in range(i + 1, len(clubs)):
                player_pairs.add((norm, frozenset({clubs[i], clubs[j]})))
    in_club = frozenset(
        (normalize_name(e["name"]), e["club"])
        for e in raw.get("in_club_homonyms", [])
    )
    coach_pairs: set[tuple[str, frozenset[str]]] = set()
    for entry in raw.get("coach_homonyms", []):
        norm = normalize_name(entry["name"])
        clubs = entry["clubs"]
        for i in range(len(clubs)):
            for j in range(i + 1, len(clubs)):
                coach_pairs.add((norm, frozenset({clubs[i], clubs[j]})))
    empty_clubs = frozenset(raw.get("known_empty_name_clubs", {}).get("clubs", []))
    return Allowlist(
        player_pairs=frozenset(player_pairs),
        in_club_players=in_club,
        coach_pairs=frozenset(coach_pairs),
        empty_name_clubs=empty_clubs,
    )


@functools.lru_cache(maxsize=1)
def load_database(root: Path | None = None) -> DatabaseSnapshot:
    base = root or Path(os.environ.get("NEOFOOT_DB_ROOT") or os.environ.get("BRASFOOT_DB_ROOT") or str(ROOT))
    manifest = tomllib.loads((base / "manifest.toml").read_text(encoding="utf-8"))
    clubs: dict[str, ClubEntry] = {}
    clubs_dir = base / "clubs"
    for country_dir in sorted(clubs_dir.iterdir()):
        if not country_dir.is_dir():
            continue
        for club_dir in sorted(country_dir.iterdir()):
            if not club_dir.is_dir():
                continue
            club_toml = club_dir / "club.toml"
            if not club_toml.is_file():
                continue
            cid = f"{country_dir.name}/{club_dir.name}"
            data = tomllib.loads(club_toml.read_text(encoding="utf-8"))
            squad = _parse_players(club_dir / "squad.csv", cid, "squad")
            youth = _parse_players(club_dir / "youth.csv", cid, "youth")
            clubs[cid] = ClubEntry(
                club_id=cid,
                folder=club_dir,
                country_folder=country_dir.name,
                slug=club_dir.name,
                data=data,
                squad=squad,
                youth=youth,
            )
    leagues: dict[str, dict] = {}
    leagues_dir = base / "leagues"
    if leagues_dir.is_dir():
        for lf in sorted(leagues_dir.glob("*.toml")):
            d = tomllib.loads(lf.read_text(encoding="utf-8"))
            leagues[lf.stem] = d
    state_leagues: dict[str, dict] = {}
    sl_dir = base / "state-leagues"
    if sl_dir.is_dir():
        for sf in sorted(sl_dir.glob("*.toml")):
            d = tomllib.loads(sf.read_text(encoding="utf-8"))
            state_leagues[sf.stem] = d
    allowlist = load_allowlist(base / ".checks" / "homonyms.toml")
    return DatabaseSnapshot(
        manifest=manifest,
        clubs=clubs,
        leagues=leagues,
        state_leagues=state_leagues,
        allowlist=allowlist,
    )
