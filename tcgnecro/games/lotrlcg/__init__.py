"""The Lord of the Rings: The Card Game.

Card data comes from Hall of Beorn (hallofbeorn.com), the only source with
every card: player, encounter, quest and Nightmare cards, plus the community
(ALeP) cards. RingsDB adds pack release dates and any player card Hall of
Beorn lacks. The first `tcgnecro catalog lotrlcg` downloads everything into
data/cache/lotrlcg/; later runs use that copy unless you pass `--refresh`.

Ported from upstream Proxy Nexus's games/lotrlcg (adapter.rs, identity.rs,
notes_on_id.md), keeping its ids so collections made there import as is:

- Hall of Beorn treats every printing as its own card, named by a slug
  ("Aragorn-RevCore"). A printing's id is that slug normalized
  ("aragorn_revcore"), and collection images are named by it:
  `aragorn_revcore@revised_core_set.jpg`. It's stored as the version's api_id.
- Printings are the same card when title, type, sphere and both faces' stats
  and text match (`card_identity`). A card's id is the slug of its earliest
  printing, by pack release date.
- Titles are the printed title, with the earliest slug's remainder added when
  several cards share it: "Aragorn (Core)", "Aragorn (TLR)".
- Community cards (Hall of Beorn's ALeP export) and RingsDB-only cards have
  no slug; their id is the normalized "name-pack" ("frodo_baggins_the_hobbit").
- Pack ids are the normalized pack name ("revised_core_set"), with "ALeP - "
  dropped and the Hobbit saga boxes named as Hall of Beorn does.

Records passed between load_source and build_catalog (and used by custom
cards, data/custom/lotrlcg/):

packs: code, name, available (release date "YYYY-MM-DD" or ""),
       group ("Official", "Nightmare", "ALeP", "Community"),
       cycle_position (RingsDB's cycle number, or null) and cycle (its
       Collection page name, or ""); see pack_group
cards: code (printing id, used in image names), name, pack_code, position,
       quantity, type (Hall of Beorn card type: "Hero", "Objective_Ally"...),
       sphere, is_unique, traits, keywords, text, shadow, flavor, subtitle,
       encounter_set, stats ({"ThreatCost": "12", ...} as printed),
       back ({"subtitle", "stats", "text"} or null), ringsdb_code, source
       ("hallofbeorn", "alep", "ringsdb"), slug (Hall of Beorn's, or ""),
       deck_limit (RingsDB's, when it has the card; optional)

A card's attrs are its first printing's record plus pack_name and
ringsdb_codes: every printing's RingsDB code, which RingsDB deck import maps
(deckbuilder.py).
"""

import csv
import io
import json
import logging
import re
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

from tcgnecro import db
from tcgnecro.games import Card, CardVersion, Catalog, Pack

log = logging.getLogger(__name__)

GAME_ID = "lotrlcg"
NAME = "The Lord of the Rings: The Card Game"
# Shown on the game's page (/games/<id>).
DESCRIPTION = (
    "A cooperative Living Card Game set in Middle-earth. Players lead heroes and allies against "
    "scenario decks of enemies, locations and treacheries, questing to complete each adventure "
    "before their threat grows too high."
)
# Logo tile used until static/logos/<id>.(svg|png|webp|jpg) exists: title, subtitle, background, text.
LOGO_TILE = ("The Lord of the Rings", "The Card Game", "#3B2F14", "#F2E2B3")

HERE = Path(__file__).parent
HOB = "https://hallofbeorn.com/Export"
RINGSDB = "https://ringsdb.com/api/public"
DRAGNCARDS_TSVS = "https://api.github.com/repos/seastan/dragncards-lotrlcg-plugin/contents/tsvs?ref=alep"
USER_AGENT = "tcgnecro (+https://github.com/mcwookie/tcg-necropolis)"
# Seconds to wait on one download. The Docker container loads catalogs before
# it starts serving, so a stalled source mustn't hold the site down for long;
# a failed download keeps the cached copy (or, the first time, skips the game).
TIMEOUT = 90

# Hall of Beorn card types by generic back. Quest-like cards have their own backs.
PLAYER_TYPES = {"Hero", "Ally", "Attachment", "Event", "Treasure", "Contract",
                "Player_Side_Quest", "Player_Objective"}
QUEST_TYPES = {"Quest", "Campaign", "Nightmare_Setup", "GenCon_Setup", "Setup", "Scenario"}

# Collections store landscape cards sideways in a portrait slot. Quests are
# turned so their title reads bottom to top, side quests top to bottom.
TURNED_CLOCKWISE_TO_READ = {"Quest": 90, "Encounter_Side_Quest": 270, "Player_Side_Quest": 270}

STAT_KEYS = ("Threat", "ThreatCost", "ResourceCost", "Willpower", "Attack", "Defense",
             "HitPoints", "QuestPoints", "EngagementCost", "StageNumber")


def cache_dir() -> Path:
    return db.data_dir() / "cache" / GAME_ID


def fetch_json(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return json.load(response)


SOURCES = {
    "hob_player.json": f"{HOB}/PlayerCards",
    "hob_encounter.json": f"{HOB}/EncounterCards",
    "hob_quest.json": f"{HOB}/QuestCards",
    "hob_alep.json": f"{HOB}/ALeP",
    "ringsdb_cards.json": f"{RINGSDB}/cards/",
    "ringsdb_packs.json": f"{RINGSDB}/packs/",
}


# DragnCards' per-pack ALeP sheets that aren't real releases.
DRAGNCARDS_SKIP = ("Scratch", "Backup", "Placeholder")


def fetch_dragncards_alep() -> list[dict]:
    """Every row of the ALeP card sheets in the DragnCards LOTR plugin (its
    `alep` branch). Hall of Beorn's ALeP export lacks some ALeP encounter and
    quest cards (The Brandywine Pursuit, quest stages); these fill them in."""
    rows = []
    for entry in fetch_json(DRAGNCARDS_TSVS):
        if not entry["name"].endswith(".tsv") or entry["name"] == "cardDb.tsv":
            continue
        request = urllib.request.Request(entry["download_url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            text = response.read().decode("utf-8")
        for row in csv.DictReader(io.StringIO(text), delimiter="\t"):
            if row.get("packName"):
                rows.append(row)
    return rows


def download(refresh: bool = False) -> dict[str, object]:
    """The raw downloads by file name, from the cache when present."""
    cache = cache_dir()
    names = [*SOURCES, "dragncards_alep.json"]
    if refresh or not all((cache / name).exists() for name in names):
        cache.mkdir(parents=True, exist_ok=True)
        try:
            fetched = {name: fetch_json(url) for name, url in SOURCES.items()}
        except Exception as e:   # unreachable, timed out, or not JSON (an error page)
            if all((cache / name).exists() for name in SOURCES):
                log.warning("Couldn't download LOTR card data (%s); using the cached copy", e)
                return {name: json.loads((cache / name).read_text())
                        for name in [*SOURCES, "dragncards_alep.json"] if (cache / name).exists()}
            # The catalog command reports this and carries on with the other games.
            raise urllib.error.URLError(f"LOTR card data: {e}") from e
        try:
            fetched["dragncards_alep.json"] = fetch_dragncards_alep()
        except Exception as e:  # GitHub rate limits, network
            log.warning("Couldn't download DragnCards' ALeP cards: %s", e)
            old = cache / "dragncards_alep.json"
            fetched["dragncards_alep.json"] = json.loads(old.read_text()) if old.exists() else []
        for name, data in fetched.items():   # only write once everything arrived
            (cache / name).write_text(json.dumps(data))
    return {name: json.loads((cache / name).read_text()) for name in names}


# ----- names and ids -----------------------------------------------------------

# Characters NFKD drops but upstream's `deunicode` spells out, so ids match
# filenames upstream made ("Escorted “Prisoners”" -> escorted__prisoners_).
_DEUNICODE = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "≤": "<=", "≥": ">=",
                            "–": "-", "—": "--", "…": "..."})


def normalize(text: str) -> str:
    """Upstream's normalize_title: ASCII, lower case, anything else "_"."""
    return db.normalize_title((text or "").translate(_DEUNICODE))


def canonical_pack_name(name: str) -> str:
    """RingsDB's pack name as Hall of Beorn spells it."""
    cleaned = (name or "").replace("ALeP - ", "").replace(".English", "")
    if cleaned in ("Over Hill and Under Hill", "On the Doorstep"):
        return f"The Hobbit: {cleaned}"
    return cleaned


def pack_id(name: str) -> str:
    return normalize(canonical_pack_name(name))


def ffg_release_dates() -> dict[str, str]:
    """pack id -> FFG's release date. Wins over RingsDB, which dates some
    reprint products (The Dark of Mirkwood) by their original contents."""
    data = json.loads((HERE / "ffg_release_dates.json").read_text())
    return {normalize(name): entry["released"] for name, entry in data.items()}


# ----- converting the downloads into records --------------------------------------

def _joined(value) -> str:
    if isinstance(value, list):
        return " ".join(v.strip() for v in value if v).strip()
    return (value or "").strip()


def _face(face: dict | None) -> dict | None:
    if not face:
        return None
    stats = {k: v for k, v in (face.get("Stats") or {}).items() if v not in (None, "")}
    return {"subtitle": face.get("Subtitle") or "", "stats": stats,
            "text": [t for t in (face.get("Text") or []) if t]}


def hob_record(c: dict) -> dict:
    front = c.get("Front") or {}
    encounter = c.get("EncounterInfo") or {}
    return {
        "code": normalize(c["Slug"]),
        "slug": c["Slug"],
        "name": c["Title"],
        "pack_code": pack_id(c["CardSet"]),
        "position": c.get("Number"),
        "quantity": c.get("Quantity"),
        "type": c.get("CardType") or "",
        "sphere": c.get("Sphere") or "",
        "is_unique": bool(c.get("IsUnique")),
        "traits": _joined(front.get("Traits")),
        "keywords": _joined(front.get("Keywords")),
        "text": _joined(front.get("Text")),
        "shadow": (front.get("Shadow") or "").strip(),
        "flavor": (front.get("FlavorText") or "").strip(),
        "subtitle": front.get("Subtitle") or "",
        "stats": (_face(front) or {}).get("stats", {}),
        "front_text": [t for t in (front.get("Text") or []) if t],
        "back": _face(c.get("Back")),
        "encounter_set": encounter.get("EncounterSet") or "",
        "ringsdb_code": c.get("RingsDbCardId") or "",
        "source": "hallofbeorn",
    }


def _hob_type(type_code: str) -> str:
    """RingsDB-style type code ("objective-ally") -> Hall of Beorn's ("Objective_Ally")."""
    return "_".join(part.capitalize() for part in (type_code or "").split("-"))


RINGSDB_STATS = {"threat": "ThreatCost", "cost": "ResourceCost", "willpower": "Willpower",
                 "attack": "Attack", "defense": "Defense", "health": "HitPoints",
                 "quest_points": "QuestPoints", "engagement_cost": "EngagementCost"}


def flat_record(c: dict, source: str) -> dict:
    """A RingsDB-format card (RingsDB itself, or Hall of Beorn's ALeP export)."""
    pid = pack_id(c["pack_name"])
    stats = {mine: str(c[theirs]) for theirs, mine in RINGSDB_STATS.items()
             if c.get(theirs) not in (None, "")}
    if c.get("type_code") == "hero" and "ThreatCost" not in stats and c.get("threat") is not None:
        stats["ThreatCost"] = str(c["threat"])
    return {
        "code": normalize(f"{c['name']}-{pid}"),
        "slug": "",
        "name": c["name"],
        "pack_code": pid,
        "position": c.get("position"),
        "quantity": c.get("quantity"),
        "type": _hob_type(c.get("type_code")),
        "sphere": c.get("sphere_name") or "",
        "is_unique": bool(c.get("is_unique")),
        "traits": c.get("traits") or "",
        "keywords": c.get("keywords") or "",
        "text": c.get("text") or "",
        "shadow": c.get("shadow") or "",
        "flavor": c.get("flavor") or "",
        "subtitle": "",
        "stats": stats,
        "front_text": [c["text"]] if c.get("text") else [],
        "back": None,
        "encounter_set": c.get("encounter_set") or "",
        "ringsdb_code": c.get("code") if source == "ringsdb" else "",
        "source": source,
    }


DRAGNCARDS_STATS = {"cost": "ResourceCost", "threat": "Threat", "willpower": "Willpower",
                    "attack": "Attack", "defense": "Defense", "hitPoints": "HitPoints",
                    "questPoints": "QuestPoints", "engagementCost": "EngagementCost"}


def dragncards_record(r: dict) -> dict:
    pid = pack_id(r["packName"])
    card_type = (r.get("type") or "").replace(" ", "_")
    stats = {mine: r[theirs] for theirs, mine in DRAGNCARDS_STATS.items() if r.get(theirs)}
    if card_type == "Hero" and "Threat" in stats:
        stats["ThreatCost"] = stats.pop("Threat")
    try:
        position = int(r.get("numberInPack") or "")
    except ValueError:
        position = None
    return {
        "code": normalize(f"{r['name']}-{pid}"),
        "slug": "",
        "name": r["name"],
        "pack_code": pid,
        "position": position,
        "quantity": int(r["deckbuilderQuantity"]) if (r.get("deckbuilderQuantity") or "").isdigit() else None,
        "type": card_type,
        "sphere": r.get("sphere") or "",
        "is_unique": r.get("unique") == "1",
        "traits": r.get("traits") or "",
        "keywords": r.get("keywords") or "",
        "text": r.get("text") or "",
        "shadow": r.get("shadow") or "",
        "flavor": "",
        "subtitle": "",
        "stats": stats,
        "front_text": [r["text"]] if r.get("text") else [],
        "back": None,
        "encounter_set": r.get("encounterSet") or "",
        "ringsdb_code": "",
        "source": "dragncards",
    }


def load_source(refresh: bool = False) -> tuple[list[dict], list[dict]]:
    raw = download(refresh)
    ringsdb_packs = raw["ringsdb_packs.json"]
    alep_pack_ids = {pack_id(p["name"]) for p in ringsdb_packs if p["name"].startswith("ALeP - ")}
    dates = {pack_id(p["name"]): p.get("available") or "" for p in ringsdb_packs}
    dates.update(ffg_release_dates())
    cycles = ringsdb_cycles(ringsdb_packs)

    packs: dict[str, dict] = {}

    def add_pack(name: str, official: bool) -> str:
        pid = pack_id(name)
        if pid not in packs:
            if official:
                group = "Nightmare" if name.endswith("Nightmare") else "Official"
                display = canonical_pack_name(name)
            else:
                group = "ALeP" if pid in alep_pack_ids or name.startswith("ALeP") else "Community"
                display = f"{group} - {canonical_pack_name(name)}"
            cycle_position, cycle = cycles.get(cycle_pack_id(pid, cycles), (None, ""))
            packs[pid] = {"code": pid, "name": display, "available": dates.get(pid, ""),
                          "group": group, "cycle_position": cycle_position, "cycle": cycle}
        return pid

    cards: list[dict] = []
    seen: set[tuple[str, str]] = set()
    provided: set[tuple[str, int]] = set()   # (pack, position) with a card already

    by_key: dict[tuple[str, str], dict] = {}

    def add(record: dict) -> None:
        key = (record["code"], record["pack_code"])
        if key in seen:
            return
        seen.add(key)
        by_key[key] = record
        if record.get("position") is not None:
            provided.add((record["pack_code"], record["position"]))
        cards.append(record)

    for name in ("hob_player.json", "hob_encounter.json", "hob_quest.json"):
        for c in raw[name]:
            add_pack(c["CardSet"], official=True)
            add(hob_record(c))

    for c in raw["hob_alep.json"]:
        if c.get("is_official", True):
            continue          # the official cards came from the exports above
        add_pack(c["pack_name"], official=False)
        add(flat_record(c, "alep"))

    dc_codes: set[tuple[str, str]] = set()
    for r in raw.get("dragncards_alep.json") or []:
        if any(word in r["packName"] for word in DRAGNCARDS_SKIP):
            continue
        record = dragncards_record(r)
        key = (record["code"], record["pack_code"])
        if key in seen or (key not in dc_codes and (record["pack_code"], record["position"]) in provided):
            continue      # Hall of Beorn already has it (by name, or by pack position)
        dc_codes.add(key)
        add_pack(r["packName"], official=False)
        add(record)

    # Hall of Beorn gives some printings another card's RingsDB code (the
    # Dream-chaser hero pack's "12002" is RingsDB's Rúmil); drop those.
    ringsdb_names = {c["code"]: _ringsdb_name(c["name"]) for c in raw["ringsdb_cards.json"] if c.get("code")}
    for card in cards:
        code = card.get("ringsdb_code")
        if code in ringsdb_names and ringsdb_names[code] != _ringsdb_name(card["name"]):
            card["ringsdb_code"] = ""

    # RingsDB: only player cards Hall of Beorn doesn't have (matched by pack
    # position). RingsDB lists a card once, with its reprints under `packs`;
    # a reprint becomes a printing of the card it reprints (`reprint_of`).
    # Several RingsDB cards can share a position (Messenger of the King
    # heroes keep their original's), so only earlier sources' positions count.
    earlier = set(provided)
    by_ringsdb = {c["ringsdb_code"]: c["code"] for c in cards if c.get("ringsdb_code")}
    at_position = {(c["pack_code"], c["position"]): c for c in cards if c.get("position") is not None}
    for c in raw["ringsdb_cards.json"]:
        printings = c.get("packs") or [{"pack_name": c["pack_name"], "position": c.get("position"),
                                        "quantity": c.get("quantity")}]
        original = by_ringsdb.get(c["code"])
        for printing in printings:
            pid = pack_id(printing["pack_name"])
            if printing.get("position") is not None and (pid, printing["position"]) in earlier:
                # Already here from Hall of Beorn's ALeP export or DragnCards: if
                # RingsDB says it reprints another card, it's a printing of that one.
                there = at_position.get((pid, printing["position"]))
                if (original and there and not there.get("slug") and there["code"] != original
                        and normalize(there["name"]) == normalize(c["name"])):
                    there["reprint_of"] = original
                continue
            record = flat_record({**c, "pack_name": printing["pack_name"],
                                  "position": printing.get("position"),
                                  "quantity": printing.get("quantity")}, "ringsdb")
            if original and original != record["code"]:
                record["reprint_of"] = original
            original = original or record["code"]
            add_pack(printing["pack_name"], official=not printing["pack_name"].startswith("ALeP - "))
            same = by_key.get((record["code"], record["pack_code"]))
            if same is not None and same.get("ringsdb_code") != c["code"]:
                # Another RingsDB card with this name in this pack. The same
                # card listed twice keeps one id, and its code stands for it
                # too; a different card (the two "(MotK) Anborn" heroes, or
                # ALeP's and FFG's Messenger of the King packs, which share a
                # pack id) gets its pack position added to its id.
                if (same.get("type"), same.get("stats")) == (record["type"], record["stats"]):
                    same.setdefault("ringsdb_extra_codes", []).append(c["code"])
                    continue
                record["code"] = normalize(f"{c['name']}-{pid}-{printing.get('position')}")
            add(record)

    # Give every printing RingsDB has its RingsDB code, found by pack and
    # position (and name), for RingsDB deck import: Hall of Beorn lacks codes
    # for community cards and has none, or wrong ones, for some printings.
    by_position: dict[tuple[str, int], list[dict]] = {}
    for card in cards:
        if card.get("position") is not None:
            by_position.setdefault((card["pack_code"], card["position"]), []).append(card)
    for c in raw["ringsdb_cards.json"]:
        printings = c.get("packs") or [{"pack_name": c["pack_name"], "position": c.get("position")}]
        for printing in printings:
            for card in by_position.get((pack_id(printing["pack_name"]), printing.get("position")), []):
                if not card.get("ringsdb_code") and _ringsdb_name(card["name"]) == _ringsdb_name(c["name"]):
                    card["ringsdb_code"] = c["code"]

    # RingsDB's deck limit ("Limit 1 per deck." cards), for the deck builder.
    limits = {c["code"]: c["deck_limit"] for c in raw["ringsdb_cards.json"]
              if c.get("code") and isinstance(c.get("deck_limit"), int)}
    for card in cards:
        if card.get("ringsdb_code") in limits:
            card["deck_limit"] = limits[card["ringsdb_code"]]

    return list(packs.values()), cards


def _ringsdb_name(name: str) -> str:
    """A name to compare across sources: RingsDB names Messenger of the King
    heroes "(MotK) Rosie Cotton"."""
    return normalize((name or "").replace("(MotK) ", ""))


# ----- identity and titles ----------------------------------------------------------

def _words(paragraphs) -> str:
    text = unicodedata.normalize("NFKD", " ".join(paragraphs or [])).encode("ascii", "ignore").decode()
    return "_".join(re.findall(r"[a-z0-9]+", text.lower()))


def _face_key(subtitle: str, stats: dict, text) -> str:
    return "|".join((",".join(str(stats.get(k) or "") for k in STAT_KEYS), _words(text), subtitle or ""))


def card_identity(card: dict) -> str:
    """Two Hall of Beorn printings are one card when this matches. Cards
    without a slug (community, RingsDB-only, custom) are always their own card."""
    if not card.get("slug"):
        return "code:" + card["code"]
    back = card.get("back")
    back_key = _face_key(back["subtitle"], back["stats"], back["text"]) if back else ""
    return "|".join((normalize(card["name"]), card.get("type") or "", card.get("sphere") or "",
                     _face_key(card.get("subtitle"), card.get("stats") or {}, card.get("front_text")),
                     back_key))


UNDATED = "9999-99-99"


def printing_card_ids(cards: list[dict], dates: dict[str, str]) -> dict[str, str]:
    """printing code -> card id: the code of that card's earliest printing.
    Undated packs count as printed last, then pack id and code break ties."""
    by_code = {c["code"]: c for c in cards}

    def ident(c: dict) -> str:
        target = by_code.get(c.get("reprint_of") or "")
        return card_identity(target) if target and target is not c else card_identity(c)

    earliest: dict[str, tuple[str, str, str]] = {}
    for c in cards:
        candidate = (dates.get(c["pack_code"]) or UNDATED, c["pack_code"], c["code"])
        key = ident(c)
        if key not in earliest or candidate < earliest[key]:
            earliest[key] = candidate
    return {c["code"]: earliest[ident(c)][2] for c in cards}


def slug_suffix(slug: str, title: str) -> str | None:
    """What a slug adds after its title: ("Aragorn-Core", "Aragorn") -> "Core"."""
    wanted = normalize(title)
    for i in range(1, len(slug)):
        if normalize(slug[:i]) == wanted:
            rest = slug[i:].lstrip("-").replace("-", " ")
            return rest or None
    return None


def card_titles(cards: list[dict], card_ids: dict[str, str],
                pack_names: dict[str, str] | None = None) -> dict[str, str]:
    """card id -> unique title. Shared titles get the earliest printing's slug
    suffix ("Aragorn (Core)"); cards without one get their pack's name, then
    their id, until every title is unique (decklists resolve by title)."""
    by_code = {c["code"]: c for c in cards}
    first = {}
    for c in cards:
        first.setdefault(card_ids[c["code"]], by_code[card_ids[c["code"]]])

    sharing: dict[str, list[str]] = {}
    for cid, c in first.items():
        sharing.setdefault(normalize(c["name"]), []).append(cid)

    titles = {}
    for cid, c in first.items():
        title = c["name"]
        if len(sharing[normalize(title)]) > 1:
            suffix = slug_suffix(c["slug"], title) if c.get("slug") else None
            suffix = suffix or (pack_names or {}).get(c["pack_code"]) or c["pack_code"].replace("_", " ").strip()
            title = f"{title} ({suffix})"
        titles[cid] = title

    # Anything still clashing (no slug, or slugs with the same suffix).
    taken: dict[str, str] = {}
    for cid in sorted(titles, key=lambda i: (bool(first[i].get("slug")) is False, i)):
        title = titles[cid]
        if normalize(title) in taken:
            title = f"{first[cid]['name']} ({cid})"
        taken[normalize(title)] = cid
        titles[cid] = title
    return titles


# ----- catalog -------------------------------------------------------------------------

def back_group_for(card_type: str) -> str:
    if card_type in PLAYER_TYPES:
        return "player"
    if card_type in QUEST_TYPES:
        return "quest"
    return "encounter"


def display_rotation(attrs: dict | None, side: str) -> int:
    """Turn the sideways-stored quests and side quests upright on screen."""
    if attrs:
        return TURNED_CLOCKWISE_TO_READ.get(attrs.get("type") or "", 0)
    return 0


# ----- Collection page groups -----------------------------------------------------

# RingsDB cycle numbers (its packs API's cycle_position) -> the Collection page
# group. A deluxe box shares its cycle's group, as do the campaign and hero
# expansions that repackage it. A number missing here (a new cycle) is named
# after its first pack.
CYCLE_LABELS = {
    1: "Core Set", 2: "Revised Core Set",
    10: "Shadows of Mirkwood",
    11: "Dwarrowdelf", 12: "Dwarrowdelf",
    13: "Against the Shadow", 14: "Against the Shadow",
    15: "The Ring-maker", 16: "The Ring-maker",
    17: "Angmar Awakened", 18: "Angmar Awakened", 19: "Angmar Awakened",
    20: "Dream-chaser", 21: "Dream-chaser", 22: "Dream-chaser",
    23: "The Haradrim", 24: "The Haradrim",
    25: "Ered Mithrin", 26: "Ered Mithrin", 27: "Ered Mithrin",
    28: "The Vengeance of Mordor", 29: "The Vengeance of Mordor",
    30: "Oaths of the Rohirrim", 31: "Oaths of the Rohirrim",
    32: "Fell Summer", 33: "Fell Summer",
    40: "The Hobbit", 41: "The Lord of the Rings",
    50: "Standalone scenarios",
    60: "Starter decks", 61: "Starter decks",
    70: "Messenger of the King Allies",
}

# Hall of Beorn packs RingsDB doesn't list, and the RingsDB pack whose cycle
# they belong to. Packs ending in " Hero Expansion", " Campaign Expansion" or
# " Preorder Promotion" are matched by what's left of the name.
CYCLE_ALIASES = {
    "the_fellowship_of_the_ring": "the_black_riders",
    "the_two_towers": "the_treason_of_saruman",
    "the_return_of_the_king": "the_flame_of_the_west",
}
_PACK_SUFFIXES = ("_hero_expansion", "_campaign_expansion", "_preorder_promotion")


def ringsdb_cycles(ringsdb_packs: list[dict]) -> dict[str, tuple[int, str]]:
    """pack id -> (cycle number, Collection page group name), from RingsDB's packs."""
    first: dict[int, str] = {}
    for p in sorted(ringsdb_packs, key=lambda p: (p.get("available") or UNDATED, p.get("position") or 0)):
        if isinstance(p.get("cycle_position"), int):
            first.setdefault(p["cycle_position"], canonical_pack_name(p["name"]))
    return {pack_id(p["name"]): (p["cycle_position"], CYCLE_LABELS.get(p["cycle_position"]) or first[p["cycle_position"]])
            for p in ringsdb_packs if isinstance(p.get("cycle_position"), int)}


def cycle_pack_id(pid: str, cycles: dict) -> str:
    """The RingsDB pack whose cycle a pack belongs to: itself, or for a Hall of
    Beorn-only pack, the one it repackages or promotes (CYCLE_ALIASES)."""
    if pid in cycles:
        return pid
    if pid in CYCLE_ALIASES:
        return CYCLE_ALIASES[pid]
    for suffix in _PACK_SUFFIXES:
        if pid.endswith(suffix):
            base = pid.removesuffix(suffix)
            # "Angmar Awakened Hero Expansion" repackages the Angmar Awakened cycle,
            # whose group RingsDB names after a pack in it.
            return base if base in cycles else next(
                (p for p, (_, name) in cycles.items() if normalize(name) == base), base)
    return pid


GROUP_ORDER = {"Official": 0, "Nightmare": 100, "ALeP": 200, "Community": 300}


def pack_group(pack: dict) -> tuple[str, int]:
    """(group name, group order) for the Collection page: official packs by
    RingsDB cycle, then Nightmare decks, then ALeP's packs by cycle, then other
    community packs. An official pack with no cycle goes under "Other packs"."""
    kind = pack.get("group") or "Official"
    cycle, position = pack.get("cycle") or "", pack.get("cycle_position")
    position = position if isinstance(position, int) else 99
    if kind == "Official":
        return (cycle, position) if cycle else ("Other packs", 99)
    if kind == "ALeP":
        return (f"ALeP - {cycle}", 200 + position) if cycle else ("ALeP", 299)
    if cycle:   # a custom pack naming its own group
        return cycle, GROUP_ORDER.get(kind, 400) + position
    return kind, GROUP_ORDER.get(kind, 400) + 99

# Custom cards (data/custom/lotrlcg/, see games/custom.py) use the card fields above.
CUSTOM_REQUIRED = ("code", "name", "pack_code", "type")
CUSTOM_PACK_REQUIRED = ("code", "name")

# Fields that only feed identity, not the deck builder.
_INTERNAL = {"front_text", "ringsdb_extra_codes"}


def load_catalog(refresh: bool = False) -> Catalog:
    return build_catalog(*load_source(refresh))


def build_catalog(packs: list[dict], cards: list[dict]) -> Catalog:
    dates = {p["code"]: p.get("available") or "" for p in packs}
    card_ids = printing_card_ids(cards, dates)
    pack_names = {p["code"]: p["name"] for p in packs}
    titles = card_titles(cards, card_ids, pack_names)

    catalog = Catalog(GAME_ID, NAME)
    catalog.packs = [
        Pack(p["code"], p["name"], p.get("available") or UNDATED, group=group, group_order=order)
        for p in packs for group, order in [pack_group(p)]
    ]
    # Every printing's RingsDB code, so RingsDB decks (which name a printing:
    # the Core Set or the Revised Core Set Aragorn) find the card.
    ringsdb_codes: dict[str, list[str]] = {}
    for c in cards:
        codes = ringsdb_codes.setdefault(card_ids[c["code"]], [])
        for code in [c.get("ringsdb_code"), *(c.get("ringsdb_extra_codes") or [])]:
            if code and code not in codes:
                codes.append(code)
    added = set()
    for c in cards:
        cid = card_ids[c["code"]]
        if cid not in added:
            added.add(cid)
            attrs = {k: v for k, v in c.items() if k not in _INTERNAL}
            attrs["ringsdb_codes"] = ringsdb_codes[cid]
            attrs["pack_name"] = pack_names.get(c["pack_code"], c["pack_code"])
            catalog.cards.append(Card(cid, titles[cid], back_group_for(c.get("type") or ""), attrs))
        catalog.versions.append(CardVersion(cid, c["pack_code"], c.get("position"), api_id=c["code"]))
    return catalog
