"""Marvel Champions: The Card Game.

Card and pack data comes from MarvelCDB's public API. The first
`tcgnecro catalog marvel_champions` downloads it into
data/cache/marvel_champions/; later runs use that copy unless you pass
`--refresh` (do that after a new expansion is released, see
docs/UPDATING_GAMES.md).

Ported from upstream's games/marvel_champions/adapter.rs, so collections and
decklists made for upstream work here:

- card ids are MarvelCDB codes ("01001a"), pack ids MarvelCDB pack codes
  ("core"), so collection images are named e.g. `01001a@core.jpg`, with the
  second face as `01001a@core~back.jpg`
- a reprint is a version of the card it reprints, not a card of its own; its
  own code is kept as the version's api_id, so images named by either code
  match (see `build`)
- only cards printed as cards of their own are kept (see `printed_cards`)
- titles are unique per card (see `card_titles`), because decklists and
  printing lookups resolve by title
"""

import json
import urllib.request
from collections import Counter
from pathlib import Path

from tcgnecro import db
from tcgnecro.games import Card, CardVersion, Catalog, Pack

GAME_ID = "marvel_champions"
NAME = "Marvel Champions"
# Shown on the game's page (/games/<id>).
DESCRIPTION = (
    "A cooperative Living Card Game where each player is a Marvel hero, switching between hero and "
    "alter-ego to stop a villain's scheme. Decks pair a hero's own cards with an aspect: Aggression, "
    "Justice, Leadership, Protection or Pool."
)
# Logo tile used until static/logos/<id>.(svg|png|webp|jpg) exists: title, subtitle, background, text.
LOGO_TILE = ('Marvel', 'Champions', '#A32D2D', '#FCEBEB')

API = "https://marvelcdb.com/api/public"
USER_AGENT = "tcgnecro (+https://github.com/mcwookie/tcg-necropolis)"

# Which generic card back a card takes, by type_code.
PLAYER_TYPES = {"hero", "alter_ego", "ally", "event", "upgrade", "support", "resource",
                "player_side_scheme"}
VILLAIN_TYPES = {"villain"}
ENCOUNTER_TYPES = {"minion", "main_scheme", "side_scheme", "attachment", "treachery",
                   "obligation", "environment", "leader",
                   "evidence_means", "evidence_motive", "evidence_opportunity"}

# Landscape card types. Marvel Champions collections store them sideways,
# turned 90° counter-clockwise (the opposite of Arkham's). Rotation is decided
# per face: the back of a two-sided card can be another type entirely
# ("Open the Dungeons", a side scheme, has the attachment Jormungand on its back).
LANDSCAPE_TYPES = {"main_scheme", "side_scheme", "player_side_scheme"}

# The card fields kept for the deck builder. MarvelCDB sends more (URLs,
# OCTGN ids, image paths) that nothing here uses. "back_name" and "reprints"
# are added here (with_back_types, build).
KEPT_FIELDS = {
    "code", "name", "real_name", "subname", "traits", "text", "real_text", "flavor",
    "pack_code", "pack_name", "pack_legacy", "position", "set_position", "quantity",
    "type_code", "type_name", "faction_code", "faction_name", "stage",
    "card_set_code", "card_set_name", "card_set_type_name_code",
    "cost", "cost_per_hero", "cost_star", "resource_energy", "deck_limit", "is_unique",
    "permanent", "double_sided", "duplicate_of_code", "linked_to_code", "back_type_code",
    "health_per_group", "health_per_hero", "base_threat_fixed", "base_threat_per_group",
    "base_threat_star", "escalation_threat_fixed", "threat_fixed", "threat_per_group",
    "attack_star", "thwart_star", "defense_star", "health_star", "recover_star",
    "scheme_star", "boost_star", "threat_star", "escalation_threat_star",
    # for the deck builder (deckbuilder.py)
    "resource_mental", "resource_physical", "resource_wild", "deck_requirements", "deck_options",
    "attack", "thwart", "defense", "recover", "scheme", "hand_size", "health", "back_name", "reprints",
}


def cache_dir() -> Path:
    return db.data_dir() / "cache" / GAME_ID


def fetch_json(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def load_source(refresh: bool = False) -> tuple[list[dict], list[dict]]:
    """(packs, cards) as MarvelCDB returns them, hidden cards included (see
    printed_cards), from the cache when present."""
    cache = cache_dir()
    packs_file, cards_file = cache / "packs.json", cache / "cards.json"
    if refresh or not (packs_file.exists() and cards_file.exists()):
        cache.mkdir(parents=True, exist_ok=True)
        packs = fetch_json(f"{API}/packs/")
        cards = fetch_json(f"{API}/cards/?encounter=1")
        packs_file.write_text(json.dumps(packs))
        cards_file.write_text(json.dumps(cards))
    return json.loads(packs_file.read_text()), json.loads(cards_file.read_text())


def display_rotation(attrs: dict | None, side: str) -> int:
    """Turn landscape faces 90° clockwise on screen (games.display_rotation).
    A back face goes by its own type (back_type_code) when it has one."""
    if not attrs:
        return 0
    type_code = (attrs.get("back_type_code") if side != "front" else None) or attrs.get("type_code")
    return 90 if type_code in LANDSCAPE_TYPES else 0


def back_group_for(card: dict) -> str | None:
    """Which generic card back a card takes: player, villain or encounter."""
    type_code = card["type_code"]
    if type_code in PLAYER_TYPES:
        return "player"
    if type_code in VILLAIN_TYPES:
        return "villain"
    if type_code in ENCOUNTER_TYPES:
        return "encounter"
    return None


def printed_cards(cards: list[dict]) -> list[dict]:
    """The cards printed as cards of their own.

    A hidden card is the second face of the card linking to it, and its image
    is that card's `~back`. SP//dr's Peni Parker is the exception: both of her
    faces are hidden and no card links to her, so she is kept as the front.

    MarvelCDB also lists most two-sided main schemes a second time under a
    plain code (`01097` beside the linked `01097a` and `01097b`). The linked
    pair describes both faces, so the plain code is dropped.
    """
    backs = {c["linked_to_code"] for c in cards if c.get("linked_to_code")}
    paired = {c["code"][:-1] for c in cards if c.get("linked_to_code") and c["code"].endswith("a")}
    kept = []
    for card in cards:
        if card.get("hidden"):
            if card.get("linked_to_code") and card["code"] not in backs:
                kept.append(card)
        elif card["code"] not in paired:
            kept.append(card)
    return kept


def original(by_code: dict[str, dict], card: dict) -> dict:
    """The card a reprint reprints (following chains), or the card itself."""
    current = card
    for _ in range(len(by_code)):
        nxt = by_code.get(current.get("duplicate_of_code") or "")
        if nxt is None:
            break
        current = nxt
    return current


def card_titles(cards: list[dict]) -> dict[str, str]:
    """One title per code, spelling apart titles that different cards share.

    Reprints share their original's title. Within a shared title, a villain or
    scheme stage names the card when no other card there has the same stage
    ("Rhino (II)"). The lowest code without one keeps the plain title, and the
    rest are spelled out by pack and position ("Endurance (core 40)"), or by
    code where two faces share a position.
    """
    by_code = {c["code"]: c for c in cards}
    sharing: dict[str, dict[str, dict]] = {}
    for card in cards:
        first = original(by_code, card)
        sharing.setdefault(db.normalize_title(card["name"]), {})[first["code"]] = first

    suffixes: dict[str, str] = {}
    for group in sharing.values():
        if len(group) < 2:
            continue
        stages = Counter(c["stage"] for c in group.values() if c.get("stage"))
        positions = Counter((c["pack_code"], c["position"]) for c in group.values())
        plain_taken = False
        for code in sorted(group):
            card = group[code]
            stage = card.get("stage")
            if stage and stages[stage] == 1:
                suffixes[code] = stage
            elif not plain_taken:
                plain_taken = True
            elif positions[(card["pack_code"], card["position"])] == 1:
                suffixes[code] = f"{card['pack_code']} {card['position']}"
            else:
                suffixes[code] = code

    titles = {}
    for card in cards:
        suffix = suffixes.get(original(by_code, card)["code"])
        titles[card["code"]] = f"{card['name']} ({suffix})" if suffix else card["name"]
    return titles


def build(cards: list[dict]) -> tuple[list[Card], list[CardVersion]]:
    """Catalog cards and versions from printed cards. A reprint becomes a
    version of its original under the reprint's pack, with the reprint's own
    code as api_id, which is what collection filenames name it by."""
    titles = card_titles(cards)
    by_code = {c["code"]: c for c in cards}
    reprints: dict[str, list[str]] = {}
    for card in cards:
        first = original(by_code, card)["code"]
        if first != card["code"]:
            reprints.setdefault(first, []).append(card["code"])
    catalog_cards, versions = [], []
    for card in cards:
        first = original(by_code, card)
        if first["code"] == card["code"]:
            # A reprint's own code (which decks on MarvelCDB may list) is kept
            # on the original, so the deck builder can map it back.
            extra = {"reprints": reprints[card["code"]]} if card["code"] in reprints else {}
            catalog_cards.append(Card(
                card["code"],
                titles[card["code"]],
                back_group_for(card),
                {k: v for k, v in card.items() if k in KEPT_FIELDS} | extra,
            ))
        versions.append(CardVersion(first["code"], card["pack_code"], card.get("position"),
                                    api_id=card["code"]))
    return catalog_cards, versions


def with_back_types(cards: list[dict]) -> list[dict]:
    """Copies of the cards with `back_type_code` and `back_name`: the type and
    name of the hidden face a two-sided card links to (its ~back image), for
    per-face rotation and for naming heroes by their alter ego."""
    by_code = {c["code"]: c for c in cards}
    out = []
    for card in cards:
        back = by_code.get(card.get("linked_to_code") or "")
        out.append(card | {"back_type_code": back["type_code"], "back_name": back["name"]} if back else card)
    return out


# Custom cards (data/custom/marvel_champions/, see games/custom.py) use MarvelCDB's fields.
CUSTOM_REQUIRED = ("code", "name", "pack_code", "position", "type_code")
CUSTOM_PACK_REQUIRED = ("code", "name")


# Packs that open a wave: the Core Set and each campaign ("story") box. The hero
# and scenario packs released after one belong to its wave, as FFG grouped them.
# MarvelCDB's API doesn't say which packs are campaign boxes (its data repo's
# pack_type_code does, and is used when present), so new boxes go here.
WAVE_STARTS = {"core", "trors", "gmw", "mts", "sm", "mut_gen", "next_evol", "aoa", "aos", "cw", "fne"}


def pack_sort_key(pack: dict) -> str | None:
    """Release date, then MarvelCDB's position for packs released together
    (a campaign box before its heroes): "2022-09-30#033"."""
    date = pack.get("available") or None
    if date and isinstance(pack.get("position"), int):
        return f"{date}#{pack['position']:03}"
    return date


def wave_groups(packs: list[dict]) -> dict[str, tuple[str, int]]:
    """pack code -> (group name, group order) for the Collection page: each
    wave, named after the box that opened it, in MarvelCDB's pack order. A
    custom pack can name its own group with `cycle`; one without a position
    goes under "Other packs" (when the official packs have positions)."""
    groups: dict[str, tuple[str, int]] = {}
    current: tuple[str, int] | None = None
    official = [p for p in packs if not p.get("cycle")]
    if any(isinstance(p.get("position"), int) for p in official):
        ordered = sorted((p for p in official if isinstance(p.get("position"), int)), key=lambda p: p["position"])
    else:   # no positions at all: release order gives the same waves
        ordered = sorted(official, key=lambda p: p.get("available") or "9999")
    for i, p in enumerate(ordered, 1):
        if current is None or p["code"] in WAVE_STARTS or p.get("pack_type_code") in ("core", "story"):
            current = (p["name"], i)
        groups[p["code"]] = current
    for p in packs:
        if p.get("cycle"):
            groups[p["code"]] = (p["cycle"], 900)
        groups.setdefault(p["code"], ("Other packs", 999))
    return groups


def load_catalog(refresh: bool = False) -> Catalog:
    return build_catalog(*load_source(refresh))


def build_catalog(packs: list[dict], cards: list[dict]) -> Catalog:
    """The catalog from MarvelCDB-style packs and cards (official plus custom)."""
    cards = with_back_types(cards)
    catalog = Catalog(GAME_ID, NAME)
    groups = wave_groups(packs)
    catalog.packs = [Pack(p["code"], p["name"], pack_sort_key(p),
                          group=groups[p["code"]][0], group_order=groups[p["code"]][1]) for p in packs]
    catalog.cards, catalog.versions = build(printed_cards(cards))
    return catalog
