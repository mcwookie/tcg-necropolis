"""The Lord of the Rings LCG deck builder and RingsDB import. Synthetic Hall of
Beorn and RingsDB downloads run through the real catalog code (load_source,
build_catalog), so these run offline. The rules follow the Rules Reference
and RingsDB's deck validation (app.deck.js)."""

import json
import urllib.error

import pytest
from fastapi.testclient import TestClient

from tcgnecro import db
from tcgnecro.deckbuilder import registry, store
from tcgnecro.deckbuilder.model import Deck
from tcgnecro.games import lotrlcg as lotr
from tcgnecro.games.lotrlcg import deckbuilder as lotr_db
from tcgnecro.games.lotrlcg.deckbuilder import PLUGIN as LOTR

from tests.test_lotrlcg import PACKS, flat, hob, raw


def player(title, slug, number, card_type="Ally", sphere="Leadership", cost="2", ringsdb="", text="Text.",
           traits="Warrior.", card_set="Core Set"):
    card = hob(title, slug, card_set, number=number, card_type=card_type, sphere=sphere, text=text,
               stats={"ResourceCost": cost} if card_type != "Hero" else {"ThreatCost": cost}, ringsdb=ringsdb)
    card["IsUnique"] = card_type == "Hero"
    card["Front"]["Traits"] = [traits]
    return card


HOB = [
    player("Aragorn", "Aragorn-Core", 1, "Hero", "Leadership", "12", ringsdb="01001", traits="Dúnedain."),
    player("Aragorn", "Aragorn-RevCore", 1, "Hero", "Leadership", "12", ringsdb="38001", card_set="Revised Core Set",
           traits="Dúnedain."),
    player("Théodred", "Theodred-Core", 2, "Hero", "Leadership", "8", ringsdb="01002"),
    player("Glóin", "Gloin-Core", 3, "Hero", "Leadership", "9", ringsdb="01003", traits="Dwarf."),
    player("Legolas", "Legolas-Core", 5, "Hero", "Tactics", "9", ringsdb="01005"),
    player("Bilbo Baggins", "Bilbo-Baggins-THOHAUH", 6, "Hero", "Baggins", "0", ringsdb="01006", traits="Hobbit."),
    player("Mirlonde", "Mirlonde-Core", 7, "Hero", "Lore", "8", ringsdb="01007"),
    player("Guard of the Citadel", "Guard-of-the-Citadel-Core", 10, ringsdb="01010"),
    player("Gandalf", "Gandalf-Core", 11, sphere="Neutral", cost="5", ringsdb="01011"),
    player("Gandalf", "Gandalf-OHaUH", 12, sphere="Neutral", cost="5", text="Other text.", ringsdb="01012"),
    player("Steward of Gondor", "Steward-of-Gondor-Core", 13, "Attachment", ringsdb="01013"),
    player("Sneak Attack", "Sneak-Attack-Core", 14, "Event", cost="1", ringsdb="01014"),
    player("Feint", "Feint-Core", 15, "Event", "Tactics", "1", ringsdb="01015"),
    player("Wizard Pipe", "Wizard-Pipe-Core", 16, "Attachment", "Neutral", "1", ringsdb="01016",
           text="Limit 1 per deck."),
    player("Bond of Friendship", "Bond-of-Friendship-TFoN", 17, "Contract", "Neutral", "", ringsdb="01017"),
    player("Messenger of the King", "Messenger-of-the-King-TLoS", 18, "Contract", "Neutral", "", ringsdb="01018"),
    # Hall of Beorn's code here is another card's (RingsDB's 01010 is Guard of the Citadel).
    player("Elfhelm", "Elfhelm-DCH", 19, "Hero", "Spirit", "10", ringsdb="01010"),
    player("Eomund", "Eomund-Core", 20, "Hero", "Spirit", "8"),
    player("Pippin", "Pippin-Core", 21, "Hero", "Lore", "6", ringsdb="01021", traits="Hobbit."),
    # Not a player card: never in the pool.
    player("Hill Troll", "Hill-Troll-Core", 30, "Enemy", sphere=""),
]


def rdb(code, name, position, pack="Core Set", type_code="ally", deck_limit=3, packs=None):
    card = flat(name, pack, position, type_code=type_code, code=code, is_official=True, packs=packs)
    card["deck_limit"] = deck_limit
    return card


RINGSDB = [
    rdb("01001", "Aragorn", 1, type_code="hero", deck_limit=1),
    rdb("38001", "Aragorn", 1, pack="Revised Core Set", type_code="hero", deck_limit=1),
    rdb("01010", "Guard of the Citadel", 10),
    rdb("01016", "Wizard Pipe", 16, deck_limit=1),
    rdb("01020", "Eomund", 20, type_code="hero", deck_limit=1),
    # Messenger of the King heroes share their original's position.
    rdb("9901001", "(MotK) Guard of the Citadel", 1, pack="Messenger of the King Allies", type_code="hero"),
    rdb("9901002", "(MotK) Gandalf", 1, pack="Messenger of the King Allies", type_code="hero"),
]
RINGSDB_PACKS = PACKS + [{"name": "Messenger of the King Allies", "available": "2020-07-30"}]


@pytest.fixture
def catalog(monkeypatch, tmp_path):
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    monkeypatch.setattr(lotr, "download", lambda refresh=False: raw(player=HOB, ringsdb=RINGSDB,
                                                                    packs=RINGSDB_PACKS))
    return lotr.load_catalog()


@pytest.fixture
def pool(catalog):
    return LOTR.build_pool([(c.id, c.title, c.attrs) for c in catalog.cards])


def deck(**slots):
    return Deck(id="t", game="lotrlcg", name="t", slots={k.lstrip("_"): v for k, v in slots.items()})


def messages(problems):
    return [p.message for p in problems if p.severity == "error"]


def legal(pool, heroes=("aragorn_core",), extra=None):
    """A legal deck: the heroes and 50 cards."""
    d = Deck(id="t", game="lotrlcg", name="t", slots={h: 1 for h in heroes})
    d.slots |= {"guard_of_the_citadel_core": 3, "steward_of_gondor_core": 3, "sneak_attack_core": 3,
                "feint_core": 3, "gandalf_core": 3}
    filler = {f"filler{i}": 3 for i in range(12)}
    for cid in filler:
        pool.cards[cid] = LOTR.build_card(cid, f"Filler {cid}", {"name": f"Filler {cid}", "type": "Event",
                                                                 "sphere": "Lore", "stats": {"ResourceCost": "1"}})
    d.slots |= filler
    d.slots["filler0"] = 2    # 15 + 35 = 50
    d.slots |= extra or {}
    return d


# ----- catalog: RingsDB codes ---------------------------------------------------------

def test_cards_carry_every_printings_ringsdb_code(catalog):
    cards = {c.id: c for c in catalog.cards}
    assert cards["aragorn_core"].attrs["ringsdb_codes"] == ["01001", "38001"]
    # Hall of Beorn's wrong code is dropped; none is filled in, as RingsDB has no Elfhelm.
    assert cards["elfhelm_dch"].attrs["ringsdb_codes"] == []
    # Filled in from RingsDB by pack and position where Hall of Beorn has none.
    assert cards["eomund_core"].attrs["ringsdb_codes"] == ["01020"]
    # RingsDB's deck limit.
    assert cards["wizard_pipe_core"].attrs["deck_limit"] == 1


def test_messenger_of_the_king_heroes_sharing_a_position_all_load(catalog):
    titles = {c.title for c in catalog.cards}
    assert {"(MotK) Guard of the Citadel", "(MotK) Gandalf"} <= titles


def test_ringsdb_cards_sharing_a_name_in_a_pack(monkeypatch, tmp_path):
    """The same card listed twice keeps one id with both codes; a different
    card of that name gets its position added to its id."""
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    motk = "Messenger of the King Allies"
    ringsdb = [rdb("9902004", "(MotK) Anborn", 4, pack=motk, type_code="hero"),
               rdb("9906114", "(MotK) Anborn", 114, pack=motk, type_code="hero"),
               rdb("9902005", "(MotK) Faramir", 5, pack=motk, type_code="hero"),
               rdb("9921005", "(MotK) Faramir", 7, pack=motk, type_code="hero")]
    ringsdb[1]["threat"] = 8     # a different Anborn
    monkeypatch.setattr(lotr, "download", lambda refresh=False: raw(ringsdb=ringsdb, packs=RINGSDB_PACKS))
    cards = {c.id: c.attrs for c in lotr.load_catalog().cards}
    assert cards["_motk__anborn_messenger_of_the_king_allies"]["ringsdb_codes"] == ["9902004"]
    assert cards["_motk__anborn_messenger_of_the_king_allies_114"]["ringsdb_codes"] == ["9906114"]
    assert cards["_motk__faramir_messenger_of_the_king_allies"]["ringsdb_codes"] == ["9902005", "9921005"]


# ----- pool --------------------------------------------------------------------------

def test_pool_has_player_cards_and_maps_ringsdb_codes(pool):
    assert "hill_troll_core" not in pool.cards
    assert pool.get("01001").id == "aragorn_core" and pool.get("38001").id == "aragorn_core"
    assert pool.get("01010").id == "guard_of_the_citadel_core"
    assert pool.get("9901001").get("kind") == "hero"
    aragorn = pool.get("aragorn_core")
    assert aragorn.get("threat") == 12 and aragorn.get("sphere") == "leadership" and aragorn.get("cost") is None
    assert pool.get("feint_core").get("cost") == 1
    assert pool.get("wizard_pipe_core").get("deck_limit") == 1
    names = [c.name for c in LOTR.identities(pool)]
    assert "Aragorn" in names and "Gandalf (Core)" not in names


def test_the_hero_picked_for_a_new_deck_becomes_its_first_hero(pool):
    d = Deck(id="t", game="lotrlcg", name="t", identity="aragorn_core")
    LOTR.start_deck(d, pool)
    assert d.identity is None and d.slots == {"aragorn_core": 1}
    assert LOTR.built_around(d, pool) == "Aragorn"


# ----- rules -------------------------------------------------------------------------

def test_a_legal_deck(pool):
    d = legal(pool, ("aragorn_core", "legolas_core", "theodred_core"))
    assert messages(LOTR.validate(d, pool)) == []
    assert LOTR.deck_size(d, pool) == 50


def test_heroes(pool):
    assert "Choose at least one hero" in messages(LOTR.validate(legal(pool, ()), pool))
    four = legal(pool, ("aragorn_core", "legolas_core", "theodred_core", "gloin_core"))
    assert "4 heroes; a deck has at most 3" in messages(LOTR.validate(four, pool))
    # Bilbo (Baggins) comes on top of three.
    assert messages(LOTR.validate(legal(pool, ("aragorn_core", "legolas_core", "theodred_core",
                                               "bilbo_baggins_thohauh")), pool)) == []
    twice = legal(pool, ("aragorn_core",), {"aragorn_core": 2})
    assert "Aragorn is a hero; one copy only" in messages(LOTR.validate(twice, pool))


def test_heroes_are_unique_by_name(pool):
    # Two Aragorn printings are one card; a different card named alike is still a clash.
    pool.cards["aragorn_tlr"] = LOTR.build_card("aragorn_tlr", "Aragorn (TLR)", {
        "name": "Aragorn", "type": "Hero", "sphere": "Tactics", "stats": {"ThreatCost": "12"}})
    d = legal(pool, ("aragorn_core", "aragorn_tlr"))
    assert "Two heroes named Aragorn; heroes are unique" in messages(LOTR.validate(d, pool))


def test_deck_size_leaves_out_heroes_and_uncosted_contracts(pool):
    d = legal(pool, extra={"bond_of_friendship_tfon": 1})
    assert LOTR.deck_size(d, pool) == 50
    d.slots["filler0"] = 1
    assert "Draw deck has 49 cards; it needs at least 50" in messages(LOTR.validate(d, pool))


def test_copies_by_title_across_cards_and_deck_limits(pool):
    d = legal(pool, extra={"gandalf_core": 2, "gandalf_ohauh": 2})   # two Gandalf cards share a title
    assert pool.get("gandalf_ohauh") is not None
    d.slots["filler0"] = 0
    d.slots = {k: v for k, v in d.slots.items() if v}
    assert "4 copies of Gandalf (limit 3)" in messages(LOTR.validate(d, pool))
    d = legal(pool, extra={"wizard_pipe_core": 2})
    assert "2 copies of Wizard Pipe (limit 1)" in messages(LOTR.validate(d, pool))
    assert LOTR.max_copies(pool.get("wizard_pipe_core"), d) == 1


def test_limit_one_from_card_text_when_ringsdb_has_no_limit():
    card = LOTR.build_card("x", "X", {"name": "X", "type": "Attachment", "sphere": "Lore",
                                      "text": "Restricted. Limit 1 per deck.", "stats": {}})
    assert card.get("deck_limit") == 1


def test_bond_of_friendship(pool):
    four = ("aragorn_core", "legolas_core", "mirlonde_core", "eomund_core")
    d = legal(pool, four, {"bond_of_friendship_tfon": 1})
    problems = messages(LOTR.validate(d, pool))
    assert not any("heroes; a deck has at most" in p for p in problems)
    assert any(p.startswith("Bond of Friendship: exactly 10 cards of each sphere") for p in problems)
    assert "3 copies of Guard of the Citadel (limit 2)" in problems
    d.slots["theodred_core"] = 1
    assert "5 heroes; a deck has at most 4 with Bond of Friendship" in messages(LOTR.validate(d, pool))
    same = legal(pool, ("aragorn_core", "theodred_core", "legolas_core", "mirlonde_core"),
                 {"bond_of_friendship_tfon": 1})
    assert "Bond of Friendship: each hero must be from a different sphere" in messages(LOTR.validate(same, pool))


def test_messenger_of_the_king(pool):
    d = legal(pool, ("aragorn_core", "legolas_core", "theodred_core"), {"messenger_of_the_king_tlos": 1})
    assert "3 heroes; a deck has at most 2 with Messenger of the King" in messages(LOTR.validate(d, pool))
    # RingsDB's "(MotK)" hero card is the ally made a hero; it doesn't count.
    motk = pool.get("9901001").id
    d = legal(pool, ("aragorn_core", "legolas_core", motk), {"messenger_of_the_king_tlos": 1})
    assert messages(LOTR.validate(d, pool)) == []


def test_starting_threat_counts_mirlonde(pool):
    d = legal(pool, ("aragorn_core", "mirlonde_core", "pippin_core"))
    assert LOTR.starting_threat(d, pool) == 12 + 8 + 6 - 2      # Mirlonde: -1 per lore hero
    stats = {s.label: s.value for s in LOTR.stats(d, pool)}
    assert stats["Threat"] == "24" and stats["Heroes"] == "3" and stats["Cards"] == "50 / 50"


def test_only_my_heroes_spheres_filter(pool):
    d = deck(aragorn_core=1)
    assert LOTR.toggle_filter("spheres", pool.get("guard_of_the_citadel_core"), d, pool)
    assert LOTR.toggle_filter("spheres", pool.get("gandalf_core"), d, pool)        # neutral
    assert not LOTR.toggle_filter("spheres", pool.get("feint_core"), d, pool)      # tactics
    assert LOTR.toggle_filter("spheres", pool.get("legolas_core"), d, pool)        # heroes always
    assert LOTR.toggle_filter("spheres", pool.get("feint_core"), deck(), pool)     # no heroes yet
    assert LOTR.is_legal(pool.get("feint_core"), d, pool)                         # spheres aren't a rule


def test_draw_odds_leave_out_heroes(pool):
    from tcgnecro.deckbuilder import stats
    d = legal(pool, ("aragorn_core",), {"bond_of_friendship_tfon": 1})
    odds = stats.draw_odds(LOTR, d, pool)
    assert odds.hand == 6 and odds.cards == 50


# ----- RingsDB import ------------------------------------------------------------------

DECKLIST = {
    "id": 123, "name": "Gondor", "date_creation": "2024-03-02T00:07:54+00:00",
    "date_update": "2024-03-02T00:07:54+00:00", "description_md": "Notes.", "user_id": 1,
    "heroes": {"38001": 1, "01005": 1}, "slots": {"38001": 1, "01005": 1, "01010": 3, "01014": 2, "99999": 1},
    "sideslots": [], "version": "1.0", "is_published": True,
}


def test_sync_link_reads_ringsdb_urls():
    assert LOTR.sync_link("https://ringsdb.com/decklist/view/123/gondor-1.0")["kind"] == "decklist"
    link = LOTR.sync_link("https://ringsdb.com/deck/view/456")
    assert link["kind"] == "deck" and link["remote_id"] == "456" and link["provider_name"] == "RingsDB"
    assert LOTR.sync_link("123")["kind"] == "decklist"
    assert LOTR.sync_link("https://arkhamdb.com/decklist/view/1") is None


def test_import_a_decklist(pool, monkeypatch):
    urls = []
    monkeypatch.setattr(lotr_db, "fetch_text", lambda url: urls.append(url) or json.dumps(DECKLIST))
    d = LOTR.import_deck("https://ringsdb.com/decklist/view/123/gondor-1.0", pool)
    assert urls == ["https://ringsdb.com/api/public/decklist/123"]
    assert d.name == "Gondor" and d.notes == "Notes." and d.identity is None
    # Codes become cards (the Revised Core Aragorn is the Core card); unknown codes stay.
    assert d.slots == {"aragorn_core": 1, "legolas_core": 1, "guard_of_the_citadel_core": 3,
                       "sneak_attack_core": 2, "99999": 1}
    assert d.side_slots == {}
    assert "Unknown cards: 99999" in messages(LOTR.validate(d, pool))


def test_import_a_shared_deck_from_its_page(pool, monkeypatch):
    page = ('<html><script>app.deck && app.deck.init(' + json.dumps(DECKLIST | {"id": 456, "history": []})
            + ');</script></html>')
    monkeypatch.setattr(lotr_db, "fetch_text", lambda url: page)
    remote = LOTR.fetch_remote(LOTR.sync_link("https://ringsdb.com/deck/view/456"), pool)
    assert remote.url == "https://ringsdb.com/deck/view/456" and remote.slots["aragorn_core"] == 1


def test_unreadable_decks_say_why(pool, monkeypatch):
    def denied(url):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, None)
    monkeypatch.setattr(lotr_db, "fetch_text", denied)
    with pytest.raises(ValueError, match="doesn't share their decks"):
        LOTR.import_deck("https://ringsdb.com/deck/view/456", pool)
    monkeypatch.setattr(lotr_db, "fetch_text", lambda url: "<html>no deck</html>")
    with pytest.raises(ValueError, match="isn't readable"):
        LOTR.import_deck("https://ringsdb.com/deck/view/456", pool)


# ----- the web pages -----------------------------------------------------------------------

@pytest.fixture
def client(catalog, monkeypatch):
    registry._pools.clear()
    conn = db.connect()
    db.store_catalog(conn, catalog)
    from tcgnecro import users
    users._cache = None
    from tcgnecro.web import app
    c = TestClient(app)
    c.post("/login/setup", data={"name": "Tester"})
    yield c
    registry._pools.clear()
    users._cache = None


def test_web_build_and_import(client, monkeypatch):
    assert "Aragorn" in client.get("/decks/identities?game=lotrlcg").text
    r = client.post("/decks", data={"game": "lotrlcg", "identity": "aragorn_core"}, follow_redirects=False)
    deck_id = r.headers["location"].split("/")[2]
    assert store.load(deck_id).slots == {"aragorn_core": 1}
    client.post(f"/decks/{deck_id}/slots/legolas_core?delta=1")
    client.post(f"/decks/{deck_id}/slots/legolas_core?delta=1")
    assert store.load(deck_id).slots["legolas_core"] == 1                  # a hero: one copy
    page = client.get(f"/decks/{deck_id}").text
    assert "Heroes" in page and "Draw deck has 0 cards" in page
    assert "Aragorn, Legolas" in client.get("/decks?game=lotrlcg").text    # built around its heroes

    monkeypatch.setattr(lotr_db, "fetch_text", lambda url: json.dumps(DECKLIST))
    r = client.post("/decks/import", data={"game": "lotrlcg", "source": "https://ringsdb.com/decklist/view/123"},
                    follow_redirects=False)
    imported = store.load(r.headers["location"].split("/")[2])
    assert imported.sync["provider"] == "ringsdb" and imported.slots["guard_of_the_citadel_core"] == 3
