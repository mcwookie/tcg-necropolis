"""The card viewer with encounter cards: every copy listed, set and encounter
positions, grouping by encounter set, thumbnails, and card backs."""

import re

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tcgnecro import collections, db, users
from tcgnecro.deckbuilder import registry
from tcgnecro.games import Card, CardVersion, Catalog, Pack
from tests.test_deckbuilder import CARDS


def enc(code, name, type_code, position, qty=1, **extra):
    return {"code": code, "name": name, "real_name": name, "type_code": type_code, "faction_code": "mythos",
            "pack_code": "core", "position": int(code[-3:]), "quantity": qty,
            "encounter_code": "torch", "encounter_name": "The Gathering", "encounter_position": position,
            "text": "", **extra}


# The Gathering: 1 + 3 + 2 = 6 cards, in encounter set order.
ENCOUNTER = [
    enc("01111", "Study", "location", 1, back_text="The back"),
    enc("01160", "Ghoul Minion", "enemy", 2, qty=3),
    enc("01163", "Grasping Hands", "treachery", 5, qty=2),
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    users._cache = None
    registry._pools.clear()
    catalog = Catalog("ahlcg", "Arkham", packs=[Pack("core", "Core Set", "2016", group="Core Set", group_order=1)])
    for c in [*CARDS, *ENCOUNTER]:   # (no other encounter sets)
        if c.get("duplicate_of_code") or c.get("encounter_code") not in (None, "torch"):
            continue
        catalog.cards.append(Card(c["code"], c["name"] + (f" ({c['xp']})" if c.get("xp") else ""), "player", c))
        catalog.versions.append(CardVersion(c["code"], "core", c["position"]))
    conn = db.connect()
    db.store_catalog(conn, catalog)
    folder = tmp_path / "collections" / "ahlcg" / "scans"
    folder.mkdir(parents=True)
    for name in ("01111@core.png", "01111@core~back.png", "01160@core.png"):
        Image.new("RGB", (630, 880), "gray").save(folder / name)
    collections.reindex(conn, warn=lambda _: None)
    conn.close()
    from tcgnecro.web import app
    c = TestClient(app)
    c.post("/login/setup", data={"name": "Brian"})
    yield c
    registry._pools.clear()
    users._cache = None


def names(html):
    return re.findall(r'class="name"[^>]*>([^<]+)', html)


def headings(html):
    return [h.rsplit(" (", 1)[0] for h in [f"{name} ({n})" for name, n in re.findall(
        r'<summary class="list-group">(?:<span[^>]*></span>)?\s*([^<]+?)\s*<span class="muted">\((\d+)\)</span>', html)]]


def test_every_copy_is_listed_with_its_encounter_position(client):
    html = client.get("/games/ahlcg/cards/list?f=1&show=other").text
    assert names(html).count("Ghoul Minion") == 3 and names(html).count("Grasping Hands") == 2
    for n in (2, 3, 4):
        assert f"The Gathering {n}/6" in html
    assert "The Gathering 6/6" in html and "Core Set #160" in html
    one = client.get("/games/ahlcg/cards/list?f=1&show=other&copies=one").text
    assert names(one).count("Ghoul Minion") == 1


def test_default_sort_is_set_then_number(client):
    html = client.get("/games/ahlcg/cards?show=other").text
    assert 'value="number" selected' in html
    assert names(client.get("/games/ahlcg/cards/list?f=1&show=other&copies=one").text) == \
        ["Ghoul Minion", "Study", "Grasping Hands"]   # by type (Enemy, Location, Treachery), then number
    by_set = names(client.get("/games/ahlcg/cards/list?f=1&show=other&copies=one&group=set").text)
    assert by_set == ["Study", "Ghoul Minion", "Grasping Hands"]   # 111, 160, 163


def test_group_by_encounter_set_in_set_order(client):
    html = client.get("/games/ahlcg/cards/list?f=1&group=encounter").text
    groups = headings(html)
    assert groups[0] == "The Gathering" and groups[-1] == "No encounter set"
    listed = names(html)
    gathering = listed[:6]
    assert gathering == ["Study", "Ghoul Minion", "Ghoul Minion", "Ghoul Minion", "Grasping Hands", "Grasping Hands"]
    assert '>Encounter set</option>' in client.get("/games/ahlcg/cards").text


def test_thumbnail_view(client):
    html = client.get("/games/ahlcg/cards/list?f=1&show=other&view=thumbs").text
    assert 'class="thumb-grid"' in html and html.count('<figure class="tile') == 6
    assert "No image" in html                                    # Grasping Hands has no scan
    assert "view=thumbs" in client.get("/games/ahlcg/cards/list?f=1&view=thumbs").headers["HX-Push-Url"]


def test_double_sided_cards_show_both_faces(client):
    html = client.get("/games/ahlcg/cards/list?f=1&show=other&copies=one").text
    study = re.search(r'<div class="name"[^>]*01111[^>]*>', html).group(0)
    assert "data-sides" in study and "01111@core~back.png" in study
    detail = client.get("/games/ahlcg/cards/01111").text
    assert "01111@core~back.png" in detail and "The back" in detail


# ----- round 3: places in the popup, groups, icons ---------------------------------

def test_popup_shows_set_number_and_the_copys_encounter_position(client):
    html = client.get("/games/ahlcg/cards/01160?copy=2").text
    assert "Core Set #160" in html and "The Gathering 3/6" in html
    assert "The Gathering 2/6" in client.get("/games/ahlcg/cards/01160").text


def test_groups_fold_and_are_never_split_between_pages(client, monkeypatch):
    from tcgnecro.deckbuilder import viewer
    monkeypatch.setattr(viewer, "PAGE_SIZE", 2)
    html = client.get("/games/ahlcg/cards/list?f=1&show=other&group=encounter").text
    assert '<details class="vgroup" open>' in html
    assert names(html).count("Ghoul Minion") == 3 and "Show more" not in html   # one group, all of it


def test_list_rows_link_each_copy(client):
    html = client.get("/games/ahlcg/cards/list?f=1&show=other").text
    assert "/games/ahlcg/cards/01160?copy=3" in html


def test_encounter_and_campaign_icons():
    from tcgnecro.games.ahlcg.icons import encounter_icon, pack_icon
    assert encounter_icon("torch", "The Gathering") == "the_gathering"
    assert encounter_icon("midnight_masks", "The Midnight Masks") == "midnight_masks"
    assert encounter_icon("zzz", "Cult of Umôrdhoth") == "cult_of_umordoth"     # close spelling
    assert encounter_icon("zzz", "Nothing Like This") is None
    assert pack_icon("dwl", 2) == "set" and pack_icon("core", 1) == "core"
    assert pack_icon("eotep", 8) == "eoe_campaign" and pack_icon("nat", 60, "Nathaniel Cho") == "nate"
    assert pack_icon("rtptc", 50) == "carcosa~inv"
    assert pack_icon("zzz", 70, "Curse of the Rougarou") == "curse_of_the_rougarou"
    from tcgnecro import icons
    assert 'class="gi-inv"' in icons.icon("ahlcg", "carcosa~inv")


def test_card_text_and_rows_use_svg_icons(client):
    from tcgnecro.deckbuilder import markup, registry
    plugin = registry.plugin("ahlcg")
    text = str(plugin.render_text("[action] Spend 1 [per_investigator] clues. [fast] [nonsense]"))
    assert "icons/ahlcg/action.svg" in text and "icons/ahlcg/per_investigator.svg" in text
    assert "icons/ahlcg/free.svg" in text and "[nonsense]" in text
    assert "icon-action" in str(markup.render("[action]", plugin.config.icons))   # no game: text badge
    html = client.get("/games/ahlcg/cards/list?f=1&q=machete&copies=one").text
    assert "icons/ahlcg/guardian.svg" in html and "icons/ahlcg/hand.svg" in html
    assert client.get("/games/ahlcg/cards/01160").text.count("icons/ahlcg/the_gathering.svg") == 1


def test_pack_sharing_its_encounter_sets_name_gets_the_campaign_in_front():
    from tcgnecro.deckbuilder.viewer import pack_label
    assert pack_label("The Boundary Beyond", "The Forgotten Age", "The Boundary Beyond") == \
        "The Forgotten Age: The Boundary Beyond"
    assert pack_label("The Forgotten Age", "The Forgotten Age", "Pnakotic Brotherhood") == "The Forgotten Age"
    assert pack_label("Core Set", "Core Set", "Core Set") == "Core Set"      # nothing to add
    assert pack_label("Core Set", "Core Set", None) == "Core Set"


def test_mythos_pack_line_and_popup_name_the_campaign(tmp_path, monkeypatch):
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    users._cache = None
    registry._pools.clear()
    catalog = Catalog("ahlcg", "Arkham", packs=[
        Pack("tfa", "The Forgotten Age", "2017", group="The Forgotten Age", group_order=4),
        Pack("tbb", "The Boundary Beyond", "2017", group="The Forgotten Age", group_order=4)])
    for c in [enc("04095", "Brotherhood Cultist", "enemy", 1, pack_code="tfa",
                  encounter_code="pnakotic_brotherhood", encounter_name="Pnakotic Brotherhood"),
              enc("04187", "Serpent of Tenochtitlan", "enemy", 27, pack_code="tbb",
                  encounter_code="the_boundary_beyond", encounter_name="The Boundary Beyond")]:
        catalog.cards.append(Card(c["code"], c["name"], "player", c))
        catalog.versions.append(CardVersion(c["code"], c["pack_code"], c["position"]))
    conn = db.connect()
    db.store_catalog(conn, catalog)
    conn.close()
    from tcgnecro.web import app
    c = TestClient(app)
    c.post("/login/setup", data={"name": "Brian"})
    try:
        html = c.get("/games/ahlcg/cards/list?f=1&show=other").text
        assert "The Forgotten Age: The Boundary Beyond #187" in html
        assert "The Forgotten Age #95" in html and "The Forgotten Age: The Forgotten Age" not in html
        assert "The Forgotten Age: The Boundary Beyond" in c.get("/games/ahlcg/cards/04187").text
    finally:
        registry._pools.clear()
        users._cache = None
