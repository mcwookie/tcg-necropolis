"""Collection page groups for the games whose source data has no cycle names:
Star Wars LCG (bundled packs), Marvel Champions (waves) and LOTR LCG (RingsDB
cycle numbers)."""

from tcgnecro.games import lotrlcg as lotr
from tcgnecro.games import marvel_champions as marvel
from tcgnecro.games import swlcg

from tests.test_lotrlcg import hob, source  # noqa: F401  (fixture)


def groups(catalog):
    """{group: [pack names]} in Collection page order."""
    out: dict[str, list[str]] = {}
    for p in sorted(catalog.packs, key=lambda p: (p.group_order, p.sort_key or "", p.name)):
        out.setdefault(p.group, []).append(p.name)
    return out


def test_swlcg_groups_deluxe_boxes_then_each_force_pack_cycle():
    catalog = swlcg.build_catalog(*swlcg.load_source())
    g = groups(catalog)
    assert list(g) == ["Core Set and deluxe expansions", "Hoth cycle", "Echoes of the Force cycle",
                       "Rogue Squadron cycle", "Endor cycle", "Opposition cycle", "Alliances cycle"]
    assert g["Core Set and deluxe expansions"] == [
        "Core Set", "Edge of Darkness", "Balance of the Force", "Between the Shadows",
        "Imperial Entanglements", "Galactic Ambitions"]
    assert g["Hoth cycle"][0] == "The Desolation of Hoth" and len(g["Hoth cycle"]) == 6
    assert all(len(packs) == 6 for name, packs in g.items() if name.endswith("cycle"))


def test_swlcg_custom_packs_name_their_own_group_or_go_last():
    assert swlcg.pack_group({"code": "fan", "name": "Fan", "position": 99}) == ("Other packs", 999)
    assert swlcg.pack_group({"code": "fan", "name": "Fan", "position": 99, "cycle": "Fan cycle"})[0] == "Fan cycle"


MARVEL_PACKS = [
    {"code": "core", "name": "Core Set", "position": 1, "available": "2019-11-01"},
    {"code": "gob", "name": "The Green Goblin", "position": 2, "available": "2019-12-20"},
    {"code": "cap", "name": "Captain America", "position": 4, "available": "2019-12-20"},
    {"code": "trors", "name": "The Rise of Red Skull", "position": 11, "available": "2020-09-04"},
    {"code": "ant", "name": "Ant-Man", "position": 13, "available": "2020-11-06"},
    {"code": "new_box", "name": "Brand New Campaign", "position": 70, "available": "2027-01-01",
     "pack_type_code": "story"},
    {"code": "new_hero", "name": "New Hero", "position": 71, "available": "2027-02-01"},
    {"code": "fan", "name": "Fan Pack"},
    {"code": "fan2", "name": "Fan Campaign", "cycle": "Fan campaign"},
]


def test_marvel_packs_group_into_waves_opened_by_core_and_campaign_boxes():
    g = marvel.wave_groups(MARVEL_PACKS)
    assert {code: name for code, (name, _) in g.items()} == {
        "core": "Core Set", "gob": "Core Set", "cap": "Core Set",
        "trors": "The Rise of Red Skull", "ant": "The Rise of Red Skull",
        "new_box": "Brand New Campaign", "new_hero": "Brand New Campaign",   # pack_type_code
        "fan": "Other packs", "fan2": "Fan campaign"}
    assert g["core"][1] < g["trors"][1] < g["new_box"][1] < g["fan2"][1] < g["fan"][1]


def test_marvel_waves_follow_release_order_without_positions():
    packs = [{k: v for k, v in p.items() if k != "position"} for p in MARVEL_PACKS[:5]]
    assert [marvel.wave_groups(packs)[p["code"]][0] for p in packs] == [
        "Core Set", "Core Set", "Core Set", "The Rise of Red Skull", "The Rise of Red Skull"]


RINGSDB_PACKS = [
    {"name": "Core Set", "available": "2011-04-20", "cycle_position": 1, "position": 1},
    {"name": "Khazad-dûm", "available": "2013-01-10", "cycle_position": 11, "position": 1},
    {"name": "The Redhorn Gate", "available": "2013-03-01", "cycle_position": 12, "position": 1},
    {"name": "The Lost Realm", "available": "2015-04-03", "cycle_position": 17, "position": 1},
    {"name": "The Black Riders", "available": "2013-09-01", "cycle_position": 41, "position": 1},
    {"name": "Brand New Box", "available": "2027-01-01", "cycle_position": 80, "position": 1},
    {"name": "ALeP - Children of Eorl", "available": "2021-03-22", "cycle_position": 30, "position": 1},
    {"name": "ALeP - The Hobbit", "available": "2024-11-07", "cycle_position": 50, "position": 94},
]


def test_lotr_packs_group_by_ringsdb_cycle(source):  # noqa: F811
    catalog = source(player=[
        hob("Aragorn", "Aragorn-Core", "Core Set"),
        hob("Gimli", "Gimli-KD", "Khazad-dûm"),
        hob("Elrond", "Elrond-RG", "The Redhorn Gate"),
        hob("Amarthiúl", "Amarthiul-TLR", "The Lost Realm"),
        hob("Arwen", "Arwen-AAHE", "Angmar Awakened Hero Expansion"),
        hob("Frodo", "Frodo-FotR", "The Fellowship of the Ring"),
        hob("Someone", "Someone-BNB", "Brand New Box"),
        hob("Loner", "Loner-X", "Mystery Product"),
    ], encounter=[hob("Spider", "Spider-N", "Passage Through Mirkwood Nightmare", card_type="Enemy")],
        packs=RINGSDB_PACKS)
    g = groups(catalog)
    assert list(g) == ["Core Set", "Dwarrowdelf", "Angmar Awakened", "The Lord of the Rings",
                       "Brand New Box", "Other packs", "Nightmare"]
    assert g["Dwarrowdelf"] == ["Khazad-dûm", "The Redhorn Gate"]
    assert g["Angmar Awakened"] == ["The Lost Realm", "Angmar Awakened Hero Expansion"]
    assert g["The Lord of the Rings"] == ["The Fellowship of the Ring"]
    assert g["Other packs"] == ["Mystery Product"]


def test_lotr_alep_and_community_packs_follow_official_ones():
    assert lotr.pack_group({"group": "ALeP", "cycle": "Oaths of the Rohirrim", "cycle_position": 30}) == (
        "ALeP - Oaths of the Rohirrim", 230)
    assert lotr.pack_group({"group": "ALeP", "cycle": "Standalone scenarios", "cycle_position": 50})[0] == (
        "ALeP - Standalone scenarios")
    assert lotr.pack_group({"group": "ALeP"}) == ("ALeP", 299)
    assert lotr.pack_group({"group": "Community"}) == ("Community", 399)
    assert lotr.pack_group({"group": "Nightmare"})[1] < lotr.pack_group({"group": "ALeP"})[1]
    assert lotr.pack_group({"group": "Official", "cycle": "The Hobbit", "cycle_position": 40}) == ("The Hobbit", 40)


def test_marvel_packs_released_together_keep_marvelcdb_order():
    box = {"code": "mut_gen", "name": "Mutant Genesis", "position": 33, "available": "2022-09-30"}
    hero = {"code": "cyclops", "name": "Cyclops", "position": 34, "available": "2022-09-30"}
    assert marvel.pack_sort_key(box) < marvel.pack_sort_key(hero)
    assert marvel.pack_sort_key(box).startswith("2022")
    assert marvel.pack_sort_key({"code": "fan", "name": "Fan"}) is None
