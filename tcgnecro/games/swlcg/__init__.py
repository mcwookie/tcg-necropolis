"""Star Wars LCG. The catalog is static JSON bundled alongside this module,
since there is no maintained online source. Edit the JSON to add or correct
packs, then run `tcgnecro catalog swlcg` (see docs/UPDATING_GAMES.md).

swlcg_packs.json, one object per pack:
    code       pack id, used in image names ("core-set")
    name       display name
    position   release order; newer packs have higher numbers

swlcg_cards.json, one object per card:
    unique_id               card id, used in image names ("0235")
    name                    printed name
    label                   unique title used by decklists; add "(set.number)"
                            when a name repeats: "Darth Vader (234.2)"
    pack_code               the pack's code
    card_type               Affiliation, Enhancement, Event, Fate, Mission, Objective, Unit
    side                    Light or Dark (picks the generic card back)
    affiliation             e.g. Jedi, Sith, Neutral
    objective_set_number    objective set the card belongs to, or null
    objective_set_sequence  position within the set (1-6), or null
    affiliation_lock        the affiliation an objective is locked to
                            ("[Jedi] affiliation only"), or null
    is_unique               unique card
    is_limited              objective says "Limit 1 per objective deck"
    cost, force_icons, resource_value, damage_capacity, edge_priority,
    combat_icons, edge_combat_icons ({unit, blast, tactics}), traits, text
                            printed values, for the deck builder; null when
                            the card has none

The rules fields came from the community swlcg-json data set.
"""

import json
from pathlib import Path

from tcgnecro.games import Card, CardVersion, Catalog, Pack

GAME_ID = "swlcg"
NAME = "Star Wars LCG"
# Shown on the game's page (/games/<id>).
DESCRIPTION = (
    "A two-player Living Card Game of the Galactic Civil War, Light Side against Dark Side. Decks are "
    "built from objective sets of six cards, and the Death Star dial counts down to the Dark Side's "
    "victory."
)
# Logo tile used until static/logos/<id>.(svg|png|webp|jpg) exists: title, subtitle, background, text.
LOGO_TILE = ('Star Wars', 'The Card Game', '#2C2C2A', '#FAC775')

HERE = Path(__file__).parent


# Landscape card types. Collections store them turned so the title reads
# bottom to top, in a portrait slot.
LANDSCAPE_TYPES = {"Objective", "Mission"}


def display_rotation(attrs: dict | None, side: str) -> int:
    """Show landscape cards (objectives, missions) turned 90° clockwise
    (games.display_rotation). Scans already stored landscape are shown as is
    (web._open)."""
    if side == "front" and attrs and attrs.get("card_type") in LANDSCAPE_TYPES:
        return 90
    return 0


def back_group_for(pack_code: str, side: str, objective_set_number: int | None) -> str | None:
    # Balance of the Force cards outside objective sets have their own backs.
    botf = pack_code == "balance-of-the-force" and objective_set_number is None
    prefix = "botf-" if botf else ""
    if side in ("Light", "Dark"):
        return prefix + side.lower()
    return None


# Custom cards (data/custom/swlcg/, see games/custom.py) use the fields above.
# `label` may be left out: it defaults to the name, made unique if it clashes.
CUSTOM_ID_FIELD = "unique_id"
CUSTOM_TITLE_FIELD = "label"
CUSTOM_REQUIRED = ("unique_id", "name", "pack_code", "card_type", "side")
CUSTOM_PACK_REQUIRED = ("code", "name", "position")


def load_source(refresh: bool = False) -> tuple[list[dict], list[dict]]:
    # Static data bundled with the code, so there is nothing to refresh.
    return (json.loads((HERE / "swlcg_packs.json").read_text()),
            json.loads((HERE / "swlcg_cards.json").read_text()))


def load_catalog(refresh: bool = False) -> Catalog:
    return build_catalog(*load_source(refresh))


# Collection page groups, by pack position: the Core Set and deluxe boxes
# together, then each cycle of six Force Packs.
DELUXE_POSITIONS = {1, 8, 9, 16, 23, 30}
CYCLES = [(2, 7, "Hoth cycle"), (10, 15, "Echoes of the Force cycle"), (17, 22, "Rogue Squadron cycle"),
          (24, 29, "Endor cycle"), (31, 36, "Opposition cycle"), (37, 42, "Alliances cycle")]


def pack_group(pack: dict) -> tuple[str, int]:
    """(group name, group order) for the Collection page. A custom pack can
    name its own group with `cycle`; otherwise one past the official packs
    goes under "Other packs"."""
    if pack.get("cycle"):
        return pack["cycle"], 900
    position = pack["position"]
    if position in DELUXE_POSITIONS:
        return "Core Set and deluxe expansions", 0
    for order, (first, last, name) in enumerate(CYCLES, 1):
        if first <= position <= last:
            return name, order
    return "Other packs", 999


def build_catalog(packs: list[dict], cards: list[dict]) -> Catalog:
    catalog = Catalog(GAME_ID, NAME)
    catalog.packs = []
    for p in packs:
        group, order = pack_group(p)
        catalog.packs.append(Pack(p["code"], p["name"], f"{p['position']:02}", group=group, group_order=order))
    for c in cards:
        catalog.cards.append(Card(
            c["unique_id"],
            c.get("label") or c["name"],
            back_group_for(c["pack_code"], c["side"], c.get("objective_set_number")),
            {k: v for k, v in c.items() if k != "label"},   # for the deck builder
        ))
        position = int(c["unique_id"]) if c["unique_id"].isdigit() else None
        catalog.versions.append(CardVersion(c["unique_id"], c["pack_code"], position))
    return catalog
