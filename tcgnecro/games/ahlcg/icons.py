"""Which icon (static/icons/ahlcg/<name>.svg) stands for an Arkham cycle,
pack or encounter set, and for classes, slots and skills.

Encounter sets are matched by ArkhamDB's encounter code, then by their name
("The Midnight Masks" -> the_midnight_masks or midnight_masks), with
ENCOUNTER_ICONS for the ones named otherwise. `tcgnecro icons ahlcg` lists
the sets and cycles that still have no icon.
"""

from difflib import get_close_matches
from functools import lru_cache

from tcgnecro import icons

GAME_ID = "ahlcg"

# ArkhamDB cycle_position (the catalog's pack group_order) -> campaign icon.
CYCLE_ICONS = {
    1: "core",                  # Night of the Zealot / Core Set
    2: "set",                   # The Dunwich Legacy
    3: "carcosa",               # The Path to Carcosa
    4: "the_forgotten_age",
    5: "the_circle_undone",
    6: "dream",                 # The Dream-Eaters
    7: "tic",                   # The Innsmouth Conspiracy
    8: "eoe",                   # Edge of the Earth
    9: "tskc",                  # The Scarlet Keys
    10: "fhvc",                 # The Feast of Hemlock Vale
    11: "tdcc",                 # The Drowned City
    61: "core_2026",            # Investigator Starter Decks (2026)
    80: "novella",
    90: "parallel",
}

# Packs whose icon differs from their cycle's (by ArkhamDB pack code).
PACK_ICONS = {
    "rcore": "core",
    "rtnotz": "rtnotz", "rtdwl": "return_to_the_dunwich_legacy", "rtptc": "return_to_the_path_to_carcosa",
    "rttfa": "return_to_the_forgotten_age", "rttcu": "rttcu",
    "fhvp": "fhvp", "tdcp": "tdcp",
}

# Encounter code -> icon, where neither the code nor the name finds it.
ENCOUNTER_ICONS = {
    "torch": "the_gathering",
    "arkham": "midnight_masks",
    "tentacles": "the_devourer_below",
    "pentagram": "dark_cult",
    "cultists": "cult_of_umordoth",
    "return_cult": "return_cult",
}

CLASSES = ("guardian", "seeker", "rogue", "mystic", "survivor", "neutral")
SKILLS = ("willpower", "intellect", "combat", "agility", "wild")


@lru_cache(maxsize=4096)
def encounter_icon(code: str | None, name: str | None = None) -> str | None:
    have = icons.names(GAME_ID)
    candidates = [ENCOUNTER_ICONS.get(code or ""), code]
    if name:
        s = icons.slug(name)
        candidates += [s, s.removeprefix("the_"), "the_" + s]
    for c in candidates:
        if c and len(c) > 2 and c in have:   # (short codes would hit generic glyphs like "x")
            return c
    if name:   # spelling differences (Umôrdhoth / umordoth)
        close = get_close_matches(icons.slug(name), have, n=1, cutoff=0.9)
        if close:
            return close[0]
    return None


def pack_icon(pack_id: str | None, cycle: int | None) -> str | None:
    have = icons.names(GAME_ID)
    for c in (PACK_ICONS.get(pack_id or ""), pack_id, CYCLE_ICONS.get(cycle) if cycle is not None else None):
        if c and c in have:
            return c
    return None


def slot_icon(slot: str) -> str | None:
    """'Hand x2' -> hand_x2."""
    name = icons.slug(slot)
    return name if icons.has(GAME_ID, name) else None
