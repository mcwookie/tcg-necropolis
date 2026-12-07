"""The card viewer (deckbuilder/viewer.py): a game's cards with the deck
builder's filters, no deck, and a Sets filter."""

import re

from tcgnecro import users
from tests.test_ownership import client, me, setup  # noqa: F401  (fixtures)


def names(html: str) -> list[str]:
    """Card names in a card list fragment, in order."""
    return re.findall(r'class="name"[^>]*>([^<]+)', html)


def headings(html: str) -> list[str]:
    return [f"{name} ({n})" for name, n in re.findall(
        r'<summary class="list-group">(?:<span[^>]*></span>)?\s*([^<]+?)\s*<span class="muted">\((\d+)\)</span>', html)]


def test_game_page_links_to_the_card_viewer(client):
    assert 'href="/games/ahlcg/cards"' in client.get("/games/ahlcg").text


def test_viewer_lists_cards_without_a_deck(client):
    page = client.get("/games/ahlcg/cards")
    assert page.status_code == 200
    html = page.text
    assert "Machete" in names(html) and "Shrivelling" in names(html)
    assert 'title="Add one"' not in html                       # no +/- controls
    assert 'name="legal"' not in html                          # deck-only toggles are left out
    assert 'name="owned"' not in html and "Set up your collection" in html
    assert 'hx-get="/games/ahlcg/cards/list"' in html
    assert "/games/ahlcg/cards/01016" in html                  # details from the viewer
    assert "in_deck" not in html
    assert client.get("/games/nope/cards").status_code == 404


def test_deck_only_toggles_are_ignored_even_if_sent(client):
    # "legal" with no deck would hide everything an investigator can't take.
    html = client.get("/games/ahlcg/cards/list?f=1&copies=one&legal=1").text
    assert "Shrivelling" in names(html)


def test_sets_filter_takes_any_number_of_sets(client):
    dwl = names(client.get("/games/ahlcg/cards/list?f=1&copies=one&set=dwl").text)
    assert sorted(dwl) == ["Tony Morgan", "Zoey Samaras"]
    # A repackaged box shows the cards it reprints, as on the Collection page.
    assert sorted(names(client.get("/games/ahlcg/cards/list?f=1&copies=one&set=dwlp").text)) == sorted(dwl)
    # Revised Core's Machete is shown as the original card.
    assert names(client.get("/games/ahlcg/cards/list?f=1&copies=one&set=rcore").text) == ["Machete"]
    both = names(client.get("/games/ahlcg/cards/list?f=1&copies=one&set=rcore&set=dwl").text)
    assert sorted(both) == ["Machete", "Tony Morgan", "Zoey Samaras"]
    # Unknown sets are ignored rather than emptying the list.
    assert "Shrivelling" in names(client.get("/games/ahlcg/cards/list?f=1&copies=one&set=bogus").text)


def test_chosen_sets_stay_ticked_and_in_the_address(client):
    r = client.get("/games/ahlcg/cards/list?f=1&copies=one&set=dwl&set=core")
    assert r.headers["HX-Push-Url"].startswith("/games/ahlcg/cards?")
    assert "set=dwl" in r.headers["HX-Push-Url"] and "set=core" in r.headers["HX-Push-Url"]
    page = client.get("/games/ahlcg/cards?f=1&set=dwl").text
    assert 'name="set" value="dwl" checked' in page
    assert 'name="set" value="core" >' in page or 'name="set" value="core" ' in page
    assert "1 chosen" in page


def test_group_by_set_uses_catalog_order_and_set_numbers(client):
    html = client.get("/games/ahlcg/cards/list?f=1&copies=one&group=set&set=core&set=dwl").text
    assert [h.rsplit(" (", 1)[0] for h in headings(html)] == ["Core Set", "The Dunwich Legacy"]
    listed = names(html)
    # Core Set first, by set number (Roland 1, his .38 6, Machete 16, Shrivelling 20).
    assert listed[:5] == ["Roland Banks", "Roland&#39;s .38 Special", "Machete", "Machete (2)", "Shrivelling"]
    assert listed[-2:] == ["Tony Morgan", "Zoey Samaras"]


def test_owned_toggle_starts_off_but_still_works(client):
    users.set_owned_packs(me().id, "ahlcg", {"dwl"})
    page = client.get("/games/ahlcg/cards").text
    assert 'name="owned" value="1" >' in page or 'name="owned" value="1" ' in page
    assert 'name="owned" value="1" checked' not in page
    assert "Machete" in names(page)
    owned = names(client.get("/games/ahlcg/cards/list?f=1&copies=one&owned=1").text)
    assert sorted(owned) == ["Tony Morgan", "Zoey Samaras"]


def test_query_box_works_without_a_deck(client):
    html = client.get('/games/ahlcg/cards/list?f=1&copies=one&query=name%20%3D%20%22machete%22').text
    assert set(names(html)) == {"Machete", "Machete (2)"}


def test_card_detail_has_no_deck_legality(client):
    html = client.get("/games/ahlcg/cards/01016").text
    assert "Machete" in html and "Allowed in this deck" not in html and "Not allowed" not in html
    assert client.get("/games/ahlcg/cards/nope").status_code == 404


def test_deck_builder_filters_still_render(client):
    r = client.post("/decks", data={"game": "ahlcg", "identity": "01001"}, follow_redirects=False)
    deck_id = r.headers["location"].split("/")[2]
    page = client.get(f"/decks/{deck_id}/edit").text
    assert f'hx-get="/decks/{deck_id}/cards"' in page and 'name="legal"' in page
    assert 'name="set"' not in page and "in_deck" in page
    assert f'href="/decks/{deck_id}/edit">Reset filters' in page
    assert f'/decks/{deck_id}/card/01016' in page


# ----- printing from the viewer -------------------------------------------------

import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from tcgnecro import collections  # noqa: E402


@pytest.fixture
def printable(client, tmp_path):
    """Scans for Core Machete, Revised Core Machete (01516) and Zoey; Tony has none."""
    folder = tmp_path / "collections" / "ahlcg" / "scans"
    folder.mkdir(parents=True)
    for name in ("01016@core.png", "01516@rcore.png", "02001@dwl.png"):
        Image.new("RGB", (630, 880), "gray").save(folder / name)
    from tcgnecro import db
    conn = db.connect()
    collections.reindex(conn, warn=lambda _: None)
    conn.close()
    return client


def test_print_link_only_when_the_game_has_scans(client):
    assert "print-these" not in client.get("/games/ahlcg/cards/list?f=1&copies=one").text


def test_print_link_carries_the_filters(printable):
    html = printable.get("/games/ahlcg/cards/list?f=1&copies=one&set=dwl&q=zoey").text
    link = re.search(r'class="btn ghost small print-these" href="([^"]+)"', html).group(1)
    assert link.startswith("/proxies?game=ahlcg&cards=") and "set%3Ddwl" in link and "q%3Dzoey" in link
    assert "Print this card" in html


def test_print_list_uses_the_chosen_sets_printing_and_quantity(printable):
    data = printable.get("/games/ahlcg/cards/print-list?f=1&set=rcore").json()
    assert [(i["card_id"], i["pack"], i["qty"], i["has_image"]) for i in data["items"]] == [("01516", "rcore", 2, True)]
    # In two chosen sets, a card is printed once, from the first.
    data = printable.get("/games/ahlcg/cards/print-list?f=1&set=core&set=rcore&q=machete").json()

    machetes = [i for i in data["items"] if i["title"] == "Machete"]
    assert [(i["card_id"], i["pack"]) for i in machetes] == [("01016", "core")]


def test_print_list_names_cards_without_scans(printable):
    data = printable.get("/games/ahlcg/cards/print-list?f=1&set=dwl").json()
    assert [i["title"] for i in data["items"]] == ["Zoey Samaras"]
    assert data["no_image"] == ["Tony Morgan"]


def test_print_list_follows_the_other_filters(printable):
    data = printable.get("/games/ahlcg/cards/print-list?f=1&q=zoey").json()
    assert [(i["card_id"], i["pack"]) for i in data["items"]] == [("02001", "dwl")]
    assert data["no_image"] == []


# ----- cards outside the deck builder ---------------------------------------------

def test_viewer_shows_encounter_cards_too(client):
    html = client.get("/games/ahlcg/cards").text            # first visit: no type defaults
    assert "Scenario Enemy" in names(html) and "Roland Banks" in names(html)
    assert "Enemy (2)" in headings(html)                     # grouped under its own type
    other = names(client.get("/games/ahlcg/cards/list?f=1&copies=one&show=other").text)
    assert other == ["Scenario Enemy"]
    deck = names(client.get("/games/ahlcg/cards/list?f=1&copies=one&show=deck").text)
    assert "Scenario Enemy" not in deck and "Machete" in deck


def test_encounter_cards_have_a_plain_detail(client):
    html = client.get("/games/ahlcg/cards/01060").text
    assert "Scenario Enemy" in html and "Enemy" in html and "01060" in html


def test_encounter_cards_print_with_the_pack(printable, tmp_path):
    Image.new("RGB", (630, 880), "gray").save(tmp_path / "collections" / "ahlcg" / "scans" / "01060@core.png")
    from tcgnecro import db
    conn = db.connect()
    collections.reindex(conn, warn=lambda _: None)
    conn.close()
    data = printable.get("/games/ahlcg/cards/print-list?f=1&set=core&show=other").json()
    assert [(i["card_id"], i["pack"], i["qty"]) for i in data["items"]] == [("01060", "core", 2)]
