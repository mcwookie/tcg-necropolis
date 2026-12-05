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
    8: "eoe_campaign",          # Edge of the Earth
    9: "tskc",                  # The Scarlet Keys
    10: "fhvc",                 # The Feast of Hemlock Vale
    11: "tdcc",                 # The Drowned City
    61: "core_2026",            # Investigator Starter Decks (2026)
    80: "novella",
    90: "parallel",
}

# Packs whose icon differs from their cycle's (by ArkhamDB pack code). A
# name ending in "~inv" is drawn with its colors reversed: the "Return to"
# boxes use their original campaign's icon that way.
PACK_ICONS = {
    "rcore": "core",
    "rtnotz": "core~inv", "rtdwl": "set~inv", "rtptc": "carcosa~inv",
    "rttfa": "the_forgotten_age~inv", "rttcu": "the_circle_undone~inv",
    "fhvp": "fhvp", "tdcp": "tdcp",
    # Investigator starter decks
    "nat": "nate", "har": "harvey", "win": "winifred", "jac": "jacqueline", "ste": "stella",
    # Standalone scenarios
    "cotr": "curse_of_the_rougarou", "coh": "carnevale", "lol": "in_the_labyrinths_of_lunacy",
    "guardians": "guardians", "hotel": "murder_at_the_excelsior_hotel", "blob": "the_blob_that_ate_everything",
    "wog": "war_of_the_outer_gods", "mtt": "machinations_through_time", "fof": "fortune_and_folly",
}

# Pack names (slugged) -> icon, for packs found by name rather than code.
PACK_NAME_ICONS = {
    "brethren_of_ash": "core_2026",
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


def pack_icon(pack_id: str | None, cycle: int | None, name: str | None = None) -> str | None:
    """The icon for a pack: its own, one found by its name, else its campaign's.
    A "Return to" box (cycle 50) with no entry takes its original campaign's
    icon reversed, found from its name ("Return to the Path to Carcosa")."""
    have = icons.names(GAME_ID)
    slug = icons.slug(name or "")
    candidates = [PACK_ICONS.get(pack_id or ""), PACK_NAME_ICONS.get(slug), pack_id if len(pack_id or "") > 2 else None]
    if cycle == 50 and slug.startswith("return_to_"):
        original = slug.removeprefix("return_to_")
        candidates += [f"{c}~inv" for c in (original, original.removeprefix("the_")) if c]
    if name:
        candidates += [slug, slug.removeprefix("the_")]
    candidates.append(CYCLE_ICONS.get(cycle) if cycle is not None else None)
    for c in candidates:
        if c and c.removesuffix("~inv") in have:
            return c
    return None


def slot_icon(slot: str) -> str | None:
    """'Hand x2' -> hand_x2."""
    name = icons.slug(slot)
    return name if icons.has(GAME_ID, name) else None
