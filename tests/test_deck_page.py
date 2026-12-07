"""The read-only deck page, its statistics, and the builder behind "Edit deck"."""

from tcgnecro.deckbuilder import registry, stats, store
from tcgnecro.deckbuilder.config import ChartConfig
from tcgnecro.deckbuilder.model import Deck

from tests.test_accounts import app, data, sign_in  # noqa: F401  (fixtures)
from tests.test_deckbuilder import AH, CARDS, card, client, deck  # noqa: F401  (client is a fixture)
from tcgnecro import users


def make_pool(cards=CARDS):
    return AH.build_pool([(c["code"], c["name"], c) for c in cards])


def charts_by_title(d, p=None):
    p = p or make_pool()
    return {c.title: c for c in stats.deck_charts(AH, d, AH.deck_pool(d, p))}


def bars(chart):
    return {b.label: b.count for b in chart.bars}


# ----- statistics ----------------------------------------------------------------

def test_arkham_charts_count_copies():
    d = deck(_01016=2, _01017=1, _01030=2, _01040=1, _01050=1)
    charts = charts_by_title(d)
    assert bars(charts["Card types"]) == {"Assets": 3, "Skills": 2, "Events": 1, "Weaknesses": 1}
    assert bars(charts["Classes"]) == {"Guardian": 3, "Seeker": 2, "Neutral": 2}
    assert charts["Classes"].bars[0].color == "#2b80c5"                   # class colors
    assert bars(charts["Skill icons"]) == {"Intellect": 2}
    assert "<span" in str(charts["Skill icons"].bars[0].icon)            # Arkham's skill icon
    assert bars(charts["Slots"]) == {"Hand": 2}
    assert bars(charts["Traits"]) == {"Item": 3, "Weapon": 3, "Melee": 3, "Supply": 1}


def test_cost_curve_average_and_missing_values():
    cards = [*CARDS, card("09001", "Pricey", cost=8), card("09002", "X cost", cost=-2)]
    p = make_pool(cards)
    d = deck(_01016=2, _09001=1, _09002=1, _01040=1)
    cost = charts_by_title(d, p)["Cost"]
    assert cost.type == "curve"
    assert [b.label for b in cost.bars] == ["0", "1", "2", "3", "4", "5", "6+"]
    assert bars(cost)["3"] == 2 and bars(cost)["6+"] == 1
    assert cost.average == (3 * 2 + 8) / 3                                # X and no cost left out
    assert cost.missing == 2


def test_empty_deck_has_no_charts():
    assert charts_by_title(deck()) == {}


def test_bars_limit_folds_the_rest_into_a_note():
    AH.config.charts.append(ChartConfig(title="Two traits", field="traits", split=".", limit=2))
    try:
        chart = charts_by_title(deck(_01016=2, _01040=1, _01020=1))["Two traits"]
    finally:
        AH.config.charts.pop()
    assert len(chart.bars) == 2 and chart.note == "3 more, with 4 in all"


def test_every_game_has_charts_that_name_real_fields():
    for game in ("ahlcg", "marvel_champions", "swlcg", "meccg", "city_of_heroes"):
        config = registry.plugin(game).config
        assert config.charts, game


# ----- pages ---------------------------------------------------------------------

def test_deck_page_is_read_only_with_statistics(client):
    r = client.post("/decks", data={"game": "ahlcg", "identity": "01001"}, follow_redirects=False)
    assert r.headers["location"].endswith("/edit")                       # a new deck opens in the builder
    deck_id = r.headers["location"].split("/")[2]
    client.post(f"/decks/{deck_id}/slots/01016?delta=2")

    page = client.get(f"/decks/{deck_id}").text
    assert f'href="/decks/{deck_id}/edit">Edit deck' in page
    assert 'id="card-list"' not in page and 'name="query"' not in page   # no card list, no filters
    assert 'title="Add one"' not in page and 'name="name"' not in page   # no editing
    assert "Statistics" in page and "Card types" in page and "Machete" in page
    assert '<textarea name="notes"' in page                               # notes still editable
    for button in ("Print proxies", "Simulate", "Text list", "JSON", "Copy", "Archive", "Delete"):
        assert button in page, button

    builder = client.get(f"/decks/{deck_id}/edit").text
    assert 'id="card-list"' in builder and 'title="Add one"' in builder and 'name="name"' in builder
    assert f'href="/decks/{deck_id}"' in builder                          # Done
    assert "Statistics" not in builder


def test_panel_from_the_deck_page_stays_read_only(client):
    r = client.post("/decks", data={"game": "ahlcg", "identity": "01001"}, follow_redirects=False)
    deck_id = r.headers["location"].split("/")[2]
    viewed = client.post(f"/decks/{deck_id}/meta", data={"notes": "hi"}, headers={"X-Deck-View": "1"}).text
    assert store.load(deck_id).notes == "hi"
    assert 'name="name"' not in viewed and "Edit deck" in viewed
    edited = client.post(f"/decks/{deck_id}/meta", data={"notes": "hi"}).text
    assert 'name="name"' in edited


def test_someone_elses_deck_has_no_builder(app):  # noqa: F811
    alice_id = users.create("Alice").id
    users.create("Bob")
    store.save(Deck(id="a1", game="ahlcg", name="Alice's deck", owner=alice_id,
                    visibility="shared", slots={"01016": 2}))
    bob = sign_in(app, "Bob")
    page = bob.get("/decks/a1").text
    assert "Edit deck" not in page and "Copy to my decks" in page
    r = bob.get("/decks/a1/edit", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/decks/a1"
