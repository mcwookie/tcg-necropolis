"""The Lord of the Rings LCG catalog: Hall of Beorn printings grouped into
cards (upstream Proxy Nexus's ids, so its collections import as is), community
cards from Hall of Beorn's ALeP export and DragnCards, and RingsDB filling in
player cards and pack dates. All offline, from synthetic downloads."""

import json

import pytest

from tcgnecro.collections import _match_printing
from tcgnecro.games import load_catalog
from tcgnecro.games import lotrlcg as lotr


def hob(title, slug, card_set, number=1, card_type="Hero", sphere="Leadership", text="Sentinel.",
        stats=None, back=None, ringsdb=""):
    return {"Title": title, "Slug": slug, "IsUnique": True, "CardType": card_type, "Sphere": sphere,
            "Front": {"Subtitle": None, "Stats": stats or {"ThreatCost": "12"}, "Traits": ["Noble."],
                      "Keywords": [], "Text": [text], "Shadow": None, "FlavorText": ""},
            "Back": back, "CardSet": card_set, "EncounterInfo": None, "Number": number,
            "Quantity": 1, "RingsDbCardId": ringsdb}


def flat(name, pack_name, position, type_code="hero", code="", is_official=False, packs=None):
    card = {"code": code, "name": name, "pack_name": pack_name, "position": position,
            "type_code": type_code, "sphere_name": "Spirit", "quantity": 1, "is_official": is_official,
            "threat": 9, "text": "Some text."}
    if packs is not None:
        card["packs"] = packs
    return card


def raw(player=(), encounter=(), quest=(), alep=(), ringsdb=(), packs=(), dragncards=()):
    return {"hob_player.json": list(player), "hob_encounter.json": list(encounter),
            "hob_quest.json": list(quest), "hob_alep.json": list(alep),
            "ringsdb_cards.json": list(ringsdb), "ringsdb_packs.json": list(packs),
            "dragncards_alep.json": list(dragncards)}


@pytest.fixture
def source(monkeypatch, tmp_path):
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    holder = {}
    monkeypatch.setattr(lotr, "download", lambda refresh=False: holder["raw"])

    def use(**kwargs):
        holder["raw"] = raw(**kwargs)
        return lotr.load_catalog()
    return use


PACKS = [{"name": "Core Set", "available": "2011-04-20"},
         {"name": "Revised Core Set", "available": "2022-11-03"},
         {"name": "The Lost Realm", "available": "2015-04-03"},
         {"name": "ALeP - The Hobbit", "available": "2024-11-07"}]


def by_title(catalog):
    return {c.title: c for c in catalog.cards}


def lookups(catalog):
    by_card_pack, by_api = {}, {}
    for v in catalog.versions:
        row = {"card_id": v.card_id, "pack_id": v.pack_id, "position": v.position, "api_id": v.api_id}
        by_card_pack.setdefault((v.card_id, v.pack_id), row)
        by_api.setdefault(v.api_id, row)
    return by_card_pack, by_api


def test_reprints_are_one_card_named_after_the_earliest_printing(source):
    catalog = source(player=[
        hob("Aragorn", "Aragorn-RevCore", "Revised Core Set"),
        hob("Aragorn", "Aragorn-Core", "Core Set", text="SENTINEL.\n"),   # cosmetic difference
    ], packs=PACKS)
    assert [c.id for c in catalog.cards] == ["aragorn_core"]
    assert sorted((v.pack_id, v.api_id) for v in catalog.versions) == [
        ("core_set", "aragorn_core"), ("revised_core_set", "aragorn_revcore")]


def test_images_named_by_hall_of_beorn_slug_match_their_printing(source):
    catalog = source(player=[hob("Aragorn", "Aragorn-RevCore", "Revised Core Set"),
                             hob("Aragorn", "Aragorn-Core", "Core Set")], packs=PACKS)
    card_id, version = _match_printing("aragorn_revcore", "revised_core_set", *lookups(catalog))
    assert card_id == "aragorn_core" and version["pack_id"] == "revised_core_set"


def test_different_cards_sharing_a_title_get_slug_suffixes(source):
    catalog = source(player=[
        hob("Aragorn", "Aragorn-Core", "Core Set"),
        hob("Aragorn", "Aragorn-TLR", "The Lost Realm", sphere="Tactics", text="Ranged."),
        hob("Valor", "Valor-Core", "Core Set", card_type="Event"),
    ], packs=PACKS)
    assert set(by_title(catalog)) == {"Aragorn (Core)", "Aragorn (TLR)", "Valor"}


def test_type_or_back_text_keeps_same_titled_printings_apart(source):
    back = {"Subtitle": None, "Stats": {"StageNumber": "1B"}, "Text": ["Forced: draw."]}
    other_back = {"Subtitle": None, "Stats": {"StageNumber": "1B"}, "Text": ["Forced: discard."]}
    catalog = source(encounter=[
        hob("Gríma", "Grima-Hero-VoI", "Core Set", card_type="Hero"),
        hob("Gríma", "Grima-Objective-Ally-VoI", "Core Set", number=2, card_type="Objective_Ally"),
    ], quest=[
        hob("Stage", "Stage-1", "Core Set", number=3, card_type="Quest", back=back),
        hob("Stage", "Stage-2", "Core Set", number=4, card_type="Quest", back=other_back),
    ], packs=PACKS)
    titles = set(by_title(catalog))
    assert {"Gríma (Hero VoI)", "Gríma (Objective Ally VoI)", "Stage (1)", "Stage (2)"} <= titles


def test_alep_cards_use_name_and_pack_ids(source):
    catalog = source(alep=[flat("Bilbo Baggins", "The Hobbit", 7),
                           flat("Aragorn", "Core Set", 1, is_official=True)],   # official: skipped
                     packs=PACKS)
    card = by_title(catalog)["Bilbo Baggins"]
    assert card.id == "bilbo_baggins_the_hobbit"
    pack = next(p for p in catalog.packs if p.id == "the_hobbit")
    assert pack.name == "ALeP - The Hobbit" and pack.group == "ALeP"
    assert len(catalog.cards) == 1


def test_ringsdb_only_fills_player_cards_hall_of_beorn_lacks(source):
    catalog = source(
        player=[hob("Aragorn", "Aragorn-Core", "Core Set", number=1, ringsdb="01001")],
        ringsdb=[flat("Aragorn", "Core Set", 1, code="01001", is_official=True),
                 flat("Bilbo Baggins", "On the Doorstep", 3, code="132003", is_official=True)],
        packs=PACKS)
    assert set(by_title(catalog)) == {"Aragorn", "Bilbo Baggins"}
    bilbo = by_title(catalog)["Bilbo Baggins"]
    assert bilbo.id == "bilbo_baggins_the_hobbit__on_the_doorstep"     # Hall of Beorn's pack name
    assert bilbo.attrs["ringsdb_code"] == "132003"


def test_a_ringsdb_reprint_is_a_printing_of_the_original_card(source):
    catalog = source(
        player=[hob("Aragorn", "Aragorn-Core", "Core Set", number=1, ringsdb="01001")],
        ringsdb=[flat("Aragorn", "Core Set", 1, code="01001", is_official=True, packs=[
            {"pack_name": "Core Set", "position": 1, "quantity": 1},
            {"pack_name": "Messenger of the King Allies", "position": 9, "quantity": 1}])],
        packs=PACKS)
    assert [c.id for c in catalog.cards] == ["aragorn_core"]
    assert {v.pack_id for v in catalog.versions} == {"core_set", "messenger_of_the_king_allies"}


def test_dragncards_fills_alep_cards_hall_of_beorn_lacks(source):
    row = {"name": "Makeshift Raft", "packName": "ALeP - The Brandywine Pursuit", "type": "Objective Ally",
           "numberInPack": "12", "sphere": "", "traits": "Raft.", "text": "", "willpower": "1",
           "unique": "0", "deckbuilderQuantity": "1"}
    dupe = {**row, "name": "Bilbo Baggins", "packName": "ALeP - The Hobbit", "numberInPack": "7"}
    scratch = {**row, "name": "Test", "packName": "Seastan Scratch Set"}
    catalog = source(alep=[flat("Bilbo Baggins", "The Hobbit", 7)], dragncards=[row, dupe, scratch],
                     packs=PACKS)
    titles = by_title(catalog)
    assert set(titles) == {"Makeshift Raft", "Bilbo Baggins"}
    raft = titles["Makeshift Raft"]
    assert raft.id == "makeshift_raft_the_brandywine_pursuit" and raft.back_group == "encounter"
    assert raft.attrs["type"] == "Objective_Ally" and raft.attrs["source"] == "dragncards"


def test_ids_spell_out_characters_like_upstream():
    # upstream's deunicode keeps curly quotes and ≤ as punctuation, which become "_"
    assert lotr.normalize("Escorted “Prisoners”-The Scouring of the Shire") == \
        "escorted__prisoners__the_scouring_of_the_shire"
    assert lotr.normalize("Lost-Soul-of-L≤rien-TDMN") == "lost_soul_of_l__rien_tdmn"
    assert lotr.normalize("Khazad-dûm") == "khazad_dum"


def test_titles_stay_unique_when_community_cards_share_them(source):
    catalog = source(player=[hob("Aragorn", "Aragorn-Core", "Core Set")],
                     alep=[flat("Aragorn", "The Hobbit", 1), flat("Aragorn", "Children of Eorl", 1)],
                     packs=PACKS)
    titles = [c.title for c in catalog.cards]
    assert len({lotr.normalize(t) for t in titles}) == len(titles) == 3
    assert "Aragorn (ALeP - The Hobbit)" in titles


def test_ffg_dates_win_over_ringsdb(source):
    catalog = source(player=[hob("Wild Wargs", "Wild-Wargs-TDoM", "The Dark of Mirkwood")],
                     packs=[{"name": "The Dark of Mirkwood", "available": "2011-04-22"}])
    pack = next(p for p in catalog.packs if p.id == "the_dark_of_mirkwood")
    assert pack.sort_key == "2021-12-01"


def test_backs_and_rotation():
    assert lotr.back_group_for("Hero") == "player"
    assert lotr.back_group_for("Quest") == "quest"
    assert lotr.back_group_for("Enemy") == "encounter"
    assert lotr.display_rotation({"type": "Quest"}, "front") == 90
    assert lotr.display_rotation({"type": "Player_Side_Quest"}, "front") == 270
    assert lotr.display_rotation({"type": "Hero"}, "front") == 0
    assert lotr.display_rotation(None, "front") == 0


def test_custom_cards_load_in_the_record_format(source, tmp_path):
    folder = tmp_path / "custom" / "lotrlcg"
    folder.mkdir(parents=True)
    (folder / "cards.json").write_text(json.dumps([
        {"code": "fan_hero_core_set", "name": "Fan Hero", "pack_code": "core_set", "type": "Hero"}]))
    source(player=[hob("Aragorn", "Aragorn-Core", "Core Set")], packs=PACKS)  # sets the download
    catalog = load_catalog("lotrlcg")
    assert catalog.custom_cards == 1
    assert by_title(catalog)["Fan Hero"].back_group == "player"


def test_a_failed_download_is_reported_as_a_download_error(monkeypatch, tmp_path):
    """The Docker start-up loads every catalog before serving: a Hall of Beorn
    outage or error page must skip LOTR, not stop the container starting."""
    import urllib.error
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))

    def broken(url):
        raise ValueError("Expecting value: line 1 column 1 (char 0)")   # an HTML error page
    monkeypatch.setattr(lotr, "fetch_json", broken)
    with pytest.raises(urllib.error.URLError):
        lotr.download(refresh=True)


def test_a_failed_refresh_keeps_the_cached_copy(monkeypatch, tmp_path):
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    cache = lotr.cache_dir()
    cache.mkdir(parents=True)
    for name in lotr.SOURCES:
        (cache / name).write_text("[]")
    monkeypatch.setattr(lotr, "fetch_json", lambda url: (_ for _ in ()).throw(TimeoutError("slow")))
    data = lotr.download(refresh=True)
    assert data["hob_player.json"] == []
