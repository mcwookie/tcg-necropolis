"""Importing arkham.build fan-made content (games/ahlcg/fmc.py, `tcgnecro import-fmc`)."""

import json

import pytest

from tcgnecro import cli
from tcgnecro.games import load_catalog
from tcgnecro.games.ahlcg import fmc

CAMPAIGN = "84b08ede-8129-4914-b0e3-f48ec649af9f"
KATE_PACK = "599da86b-59c3-484b-9adb-b9cc9de5d26d"
SCIENCE = "9c5740c3-1b34-4060-abc5-cb48e14edbe1"
KATE, STABILIZER, STUDY, RIFT, WALKER, THEORY = (
    "6b8d08d9-df88-4163-89b8-4b54779bbce7", "b1933863-69ca-41d6-953b-64a54dd33d51",
    "2a68f6ff-4659-446d-a575-76a1866c8cbd", "ac5dc7c7-8396-4525-909b-7fbc40593e95",
    "11111111-0000-0000-0000-000000000005", "5ef56cfe-2c3e-47ae-b4c7-9321a56c8f2a")
IMG = "https://eons.arkham.build/"


def campaign_file():
    """Shaped like Dark Matter's dark_matter.json."""
    loc = "22ea5204-e5a6-4c88-8001-9503799cb538"
    return {
        "meta": {"code": CAMPAIGN, "name": "Dark Matter", "date_updated": "2025-12-04T14:35:25.825Z"},
        "data": {
            "packs": [{"code": CAMPAIGN, "name": "Dark Matter", "date_release": "2025-05-30"}],
            "encounter_sets": [{"code": f"{CAMPAIGN}-the_tatterdemalion", "name": "The Tatterdemalion"}],
            "cards": [
                {"code": "e4a38217", "name": "Anachronism", "pack_code": CAMPAIGN, "position": 1,
                 "type_code": "treachery", "faction_code": "mythos", "quantity": 2,
                 "encounter_code": f"{CAMPAIGN}-anachronism", "illustrator": "Unknown",
                 "image_url": IMG + "e4a38217-Front.jpg?cachebust=1"},
                {"code": loc, "back_link": f"{loc}-back", "name": "Cargo Hold", "pack_code": CAMPAIGN,
                 "position": 22, "type_code": "location", "faction_code": "mythos", "shroud": 2, "clues": 1,
                 "clues_fixed": True, "encounter_code": f"{CAMPAIGN}-the_tatterdemalion",
                 "text": "<b>Forced</b> - After you enter the Cargo Hold: ...",
                 "image_url": IMG + f"{loc}-Front.jpg"},
                {"code": f"{loc}-back", "hidden": True, "name": "Cargo Hold", "pack_code": CAMPAIGN,
                 "position": 22, "type_code": "location", "faction_code": "mythos", "traits": "Access.",
                 "encounter_code": f"{CAMPAIGN}-the_tatterdemalion",
                 "text": "The pressure door leading to the back of the ship needs to be rewired.",
                 "image_url": IMG + f"{loc}-Back.jpg"},
                {"code": "8161c583", "name": "Cybervirus", "back_name": "Cybervirus",
                 "text": '<family "Chiller"><size 12.0>Peril.</size></family> Spend '
                         '<img src="https://eons.arkham.build/project:Images/Clover.png?x=1" width="22" height="22">'
                         ' <img src="https://eons.arkham.build/abc-the_tatterdemalion-encounter-set-icon.png">'
                         '<b>Hidden.</b>', "pack_code": CAMPAIGN,
                 "position": 29, "type_code": "enemy", "faction_code": "mythos", "enemy_fight": 2,
                 "enemy_evade": 4, "enemy_damage": 0, "enemy_horror": 2, "health": 2,
                 "health_per_investigator": True, "victory": 1,
                 "encounter_code": f"{CAMPAIGN}-the_tatterdemalion",
                 "image_url": IMG + "8161c583-Front.jpg", "back_image_url": IMG + "8161c583-Back.png"},
                {"code": "it", "name": '<family "Chiller"><b>IT</b>', "back_name": '<family "Chiller">FEAR',
                 "pack_code": CAMPAIGN, "position": 56, "type_code": "enemy", "faction_code": "mythos"},
                {"code": "9c1ffe41", "name": "Virtual Access Key", "pack_code": CAMPAIGN, "position": 21,
                 "type_code": "asset", "faction_code": "neutral", "cost": 2, "slot": "Accessory",
                 "is_unique": True, "deck_limit": 1, "skill_wild": 2,
                 "encounter_code": f"{CAMPAIGN}-the_tatterdemalion", "image_url": IMG + "9c1ffe41.jpg"},
            ],
        },
    }


def science_file():
    """Shaped like dark_matter_science_expansion.json: two packs, string requirements."""
    kate_only = f"investigator:{KATE}"
    return {
        "meta": {"code": SCIENCE, "name": "Dark Matter: Science Expansion",
                 "date_updated": "2026-11-27T15:17:22.000Z"},
        "data": {
            "packs": [{"code": KATE_PACK, "name": "The Scientist"},
                      {"code": SCIENCE, "name": "Dark Matter: Science Expansion"}],
            "encounter_sets": [],
            "cards": [
                {"code": KATE, "name": "Kate Winthrop", "subname": "The Scientist", "pack_code": KATE_PACK,
                 "position": 1, "type_code": "investigator", "faction_code": "seeker", "health": 5,
                 "sanity": 9, "skill_willpower": 3, "skill_intellect": 4, "skill_combat": 1,
                 "skill_agility": 4, "traits": "Miskatonic. Scholar.", "double_sided": True,
                 "deck_options": [{"faction": ["seeker", "neutral"], "level": {"min": 0, "max": 5}},
                                  {"text": ["[Ii]nvestigate"], "level": {"min": 0, "max": 5}},
                                  {"trait": ["science"], "level": {"min": 0, "max": 3}}],
                 "deck_requirements": f"size:30, card:{STABILIZER}, card:{STUDY}, card:{RIFT}, "
                                      "random:subtype:basicweakness",
                 "image_url": "https://img2.arkhamcards.com/cards/zdms_00001.jpg",
                 "back_image_url": "https://img2.arkhamcards.com/cards/zdms_00001b.jpg"},
                {"code": STABILIZER, "name": "Flux Stabilizer", "pack_code": KATE_PACK, "position": 2,
                 "type_code": "asset", "faction_code": "neutral", "deck_limit": 1, "slot": "Accessory",
                 "permanent": True, "restrictions": kate_only},
                {"code": STUDY, "name": "Dimensional Study", "pack_code": KATE_PACK, "position": 3,
                 "type_code": "event", "faction_code": "seeker", "deck_limit": 1, "restrictions": kate_only},
                {"code": RIFT, "name": "Dimensional Rift", "pack_code": KATE_PACK, "position": 4,
                 "type_code": "treachery", "subtype_code": "weakness", "faction_code": "neutral",
                 "deck_limit": 1, "restrictions": kate_only},
                {"code": WALKER, "name": "Rift Walker", "pack_code": KATE_PACK, "position": 5,
                 "type_code": "enemy", "subtype_code": "weakness", "faction_code": "neutral",
                 "bonded_to": "Dimensional Rift", "bonded_count": 1},
                {"code": THEORY, "name": "Grand Unified Theory", "pack_code": SCIENCE, "position": 6,
                 "type_code": "asset", "faction_code": "neutral", "xp": 3, "cost": 3, "slot": "Hand",
                 "traits": "Tome. Science.", "deck_limit": 1, "skill_wild": 1},
            ],
        },
    }


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    from tcgnecro.games import ahlcg
    official_packs = [{"code": "core", "name": "Core Set", "available": "2016", "cycle_position": 1,
                       "position": 1}]
    official_cards = [{"code": "01016", "name": "Machete", "pack_code": "core", "position": 16,
                       "type_code": "asset", "faction_code": "guardian", "xp": 0}]
    monkeypatch.setattr(ahlcg, "load_source", lambda refresh=False: (official_packs, official_cards))
    return tmp_path


def by_name(converted):
    return {c["name"]: c for c in converted.cards}


def test_campaign_cards_get_short_codes_and_folded_backs():
    out = fmc.convert(campaign_file(), "zdm")
    assert [p["code"] for p in out.packs] == ["zdm"]
    pack = out.packs[0]
    assert pack["available"] == "2025-05-30" and pack["cycle_position"] == 900
    cards = by_name(out)
    assert len(out.cards) == 5                                      # the hidden back isn't a card
    assert cards["Anachronism"]["code"] == "zdm001" and cards["Cargo Hold"]["code"] == "zdm022"
    hold = cards["Cargo Hold"]
    assert hold["back_text"].startswith("The pressure door") and hold["double_sided"]
    assert "back_name" not in hold                                  # same name both sides
    assert hold["back_traits"] == "Access."                         # differs from the front's (none)
    assert hold["encounter_code"] == "zdm_the_tatterdemalion" and hold["shroud"] == 2
    assert hold["fmc_code"] == "22ea5204-e5a6-4c88-8001-9503799cb538"
    assert "back_link" not in hold and "image_url" not in hold
    virus = cards["Cybervirus"]
    assert virus["text"] == "Peril. Spend [Clover] <b>Hidden.</b>"   # Strange Eons markup cleaned
    assert "back_name" not in virus                                 # same as the name
    assert (cards["IT"]["back_name"], cards["IT"]["code"]) == ("FEAR", "zdm056")   # names lose every tag
    key = cards["Virtual Access Key"]
    assert key["real_slot"] == "Accessory" and "slot" not in key
    assert all(c["pack_code"] == "zdm" for c in out.cards)
    # Front and back images, under tcgnecro's names.
    names = {fmc.image_filename(*image) for image in out.images}
    assert names == {"zdm001@zdm.jpg", "zdm022@zdm.jpg", "zdm022@zdm~back.jpg", "zdm029@zdm.jpg",
                     "zdm029@zdm~back.png", "zdm021@zdm.jpg"}


def test_string_requirements_and_restrictions_become_arkhamdb_objects():
    out = fmc.convert(science_file(), "zdms")
    assert [p["code"] for p in out.packs] == ["zdms_the_scientist", "zdms"]
    cards = by_name(out)
    kate = cards["Kate Winthrop"]
    assert kate["code"] == "zdms1001" and cards["Grand Unified Theory"]["code"] == "zdms2006"
    assert kate["deck_requirements"] == {
        "size": 30,
        "card": {"zdms1002": {"zdms1002": "zdms1002"}, "zdms1003": {"zdms1003": "zdms1003"},
                 "zdms1004": {"zdms1004": "zdms1004"}},
        "random": [{"target": "subtype", "value": "basicweakness"}]}
    assert cards["Flux Stabilizer"]["restrictions"] == {"investigator": {"zdms1001": "zdms1001"}}
    assert kate["deck_options"][2] == {"trait": ["science"], "level": {"min": 0, "max": 3}}


def test_parsers_take_alternatives_and_object_forms():
    codes = {"a": "x1", "b": "x2"}
    assert fmc.parse_deck_requirements("card:a:b", codes) == {"card": {"x1": {"x1": "x1", "x2": "x2"}}}
    assert fmc.parse_deck_requirements({"size": 40, "card": {"a": {"a": "a"}}}, codes) == \
        {"size": 40, "card": {"x1": {"x1": "x1"}}}
    assert fmc.parse_restrictions("trait:Science", codes) == {"trait": ["Science"]}
    assert fmc.parse_restrictions({"investigator": {"a": "a"}}, codes) == {"investigator": {"x1": "x1"}}


def test_bad_prefix_and_wrong_file_shape_are_refused(tmp_path):
    with pytest.raises(fmc.FmcError):
        fmc.convert(campaign_file(), "ZDM-1")
    path = tmp_path / "cards.json"
    path.write_text("[]")
    with pytest.raises(fmc.FmcError, match="fan-made content"):
        fmc.read_fmc(path)


def test_import_loads_into_the_catalog_and_deck_builder(data, tmp_path, capsys):
    (tmp_path / "dm.json").write_text(json.dumps(campaign_file()))
    (tmp_path / "sci.json").write_text(json.dumps(science_file()))
    cli.main(["import-fmc", str(tmp_path / "dm.json"), "--prefix", "zdm"])
    cli.main(["import-fmc", str(tmp_path / "sci.json"), "--prefix", "zdms", "--cycle", "900"])
    packs = json.loads((data / "custom" / "ahlcg" / "packs.json").read_text())
    assert [(p["code"], p["cycle_position"], p["position"]) for p in packs] == \
        [("zdm", 900, 1), ("zdms_the_scientist", 900, 2), ("zdms", 900, 3)]

    warnings = []
    catalog = load_catalog("ahlcg", warn=warnings.append)
    assert warnings == [] and catalog.custom_cards == 11
    cards = {c.id: c for c in catalog.cards}
    assert cards["zdm022"].back_group == "encounter" and cards["zdm022"].attrs["shroud"] == 2
    assert cards["zdm001"].attrs["illustrator"] == "Unknown"
    assert cards["zdms1004"].back_group == "player"                 # signature weakness

    from tcgnecro.deckbuilder import registry
    plugin = registry.plugin("ahlcg")
    assert plugin is not None
    built = {cid: plugin.build_card(cid, c.title, c.attrs) for cid, c in cards.items()}
    assert built["zdms1001"].attrs["kind"] == "investigator"
    assert built["zdms2006"].attrs["slots"] == ["Hand"] and built["zdms2006"].attrs["xp"] == 3
    assert built["zdm021"].attrs["kind"] == "story"                 # campaign story asset
    assert built["zdms1005"] is None                                # bonded, as ArkhamDB's are
    assert built["zdm029"] is None                                  # encounter enemy


def test_importing_again_replaces_its_own_cards_and_keeps_others(data, tmp_path, capsys):
    folder = data / "custom" / "ahlcg"
    folder.mkdir(parents=True)
    other = {"code": "zz001", "name": "Mine", "pack_code": "zzfan", "position": 1, "type_code": "asset"}
    (folder / "cards.json").write_text(json.dumps([other]))
    (folder / "packs.json").write_text(json.dumps([{"code": "zzfan", "name": "Mine", "cycle_position": 900}]))
    (tmp_path / "dm.json").write_text(json.dumps(campaign_file()))
    cli.main(["import-fmc", str(tmp_path / "dm.json"), "--prefix", "zdm"])
    cli.main(["import-fmc", str(tmp_path / "dm.json"), "--prefix", "zdm"])
    cards = json.loads((folder / "cards.json").read_text())
    packs = json.loads((folder / "packs.json").read_text())
    assert len(cards) == 6 and cards[0] == other
    assert [(p["code"], p["cycle_position"]) for p in packs] == [("zzfan", 900), ("zdm", 901)]
    assert len(list(folder.glob("cards.json.*.bak"))) >= 1
    assert "5 replaced from an earlier import, 1 other custom cards kept" in capsys.readouterr().out


def test_dry_run_writes_nothing(data, tmp_path, capsys):
    (tmp_path / "dm.json").write_text(json.dumps(campaign_file()))
    cli.main(["import-fmc", str(tmp_path / "dm.json"), "--prefix", "zdm", "--dry-run"])
    assert not (data / "custom").exists()
    assert "zdm022" in capsys.readouterr().out


def test_images_download_once_under_tcgnecro_names(tmp_path):
    out = fmc.convert(campaign_file(), "zdm")
    fetched = []

    def fetch(url):
        fetched.append(url)
        if "9c1ffe41" in url:
            raise OSError("404")
        return b"image"

    folder = tmp_path / "dark-matter"
    first = fmc.download_images(out, folder, fetch=fetch, sleep=lambda s: None)
    assert first["saved"] == 5 and [name for name, _ in first["failed"]] == ["zdm021@zdm.jpg"]
    assert (folder / "zdm022@zdm~back.jpg").read_bytes() == b"image"
    assert not list(folder.glob("*.part"))
    again = fmc.download_images(out, folder, fetch=fetch, sleep=lambda s: None)
    assert again["saved"] == 0 and again["skipped"] == 5            # only the failed one is retried


def test_codes_from_an_earlier_import_are_kept_when_positions_change():
    first = fmc.convert(campaign_file(), "zdm")
    moved = campaign_file()
    for card in moved["data"]["cards"]:
        card["position"] += 100                                     # the authors renumbered
    again = fmc.convert(moved, "zdm", previous=fmc.previous_codes(first.cards))
    assert {c["fmc_code"]: c["code"] for c in again.cards} == {c["fmc_code"]: c["code"] for c in first.cards}


def test_landscape_images_are_stored_sideways(tmp_path):
    from io import BytesIO

    from PIL import Image

    def picture(width, height, fmt="JPEG"):
        out = BytesIO()
        Image.new("RGB", (width, height), "white").save(out, fmt)
        return out.getvalue()

    sci = fmc.convert(science_file(), "zdms")
    assert sci.landscape == {"zdms1001"}                            # Kate, not her cards
    sized = {"zdms_00001.jpg": picture(1050, 750), "zdms_00001b.jpg": picture(750, 1050)}
    fmc.download_images(sci, tmp_path, fetch=lambda url: sized[url.rsplit("/", 1)[1]], workers=1)
    assert Image.open(tmp_path / "zdms1001@zdms_the_scientist.jpg").size == (750, 1050)
    assert Image.open(tmp_path / "zdms1001@zdms_the_scientist~back.jpg").size == (750, 1050)
    assert fmc.store_sideways(b"not an image", ".jpg") == b"not an image"


def test_downloads_retry_network_errors_but_not_missing_images():
    import urllib.error

    calls, pauses = [], []

    def flaky(url):
        calls.append(url)
        if len(calls) < 3:
            raise OSError("connection reset")
        return b"ok"

    assert fmc.fetch_with_retries("u", flaky, sleep=pauses.append) == b"ok"
    assert len(calls) == 3 and pauses == [1, 2]

    def missing(url):
        calls.append(url)
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    calls.clear()
    with pytest.raises(urllib.error.HTTPError):
        fmc.fetch_with_retries("u", missing, sleep=pauses.append)
    assert len(calls) == 1
