"""Importing and syncing arkham.build decks, against a fake of its API."""

import json
import urllib.error

import pytest

from tcgnecro import db
from tcgnecro.deckbuilder import registry, store, sync
from tests.test_sync import client, fake, import_deck, remote  # noqa: F401  (fixtures)
from tests.test_deckbuilder import card

SHARE = "https://api.arkham.build/v1/public/share/"
URL = "https://arkham.build/deck/view/yDnrS38HUTFYZHb"


def build_deck(deck_id="yDnrS38HUTFYZHb", **extra):
    return remote(deck_id, **{"source": "account", "meta": "{}", "sideSlots": None} | extra)


@pytest.fixture
def site(fake):  # noqa: F811
    """`fake` keys anything that isn't ArkhamDB's API by its whole URL."""
    return fake


def plugin():
    return registry.plugin("ahlcg")


@pytest.mark.parametrize("url, provider, kind, remote_id", [
    (URL, "arkham.build", "deck", "yDnrS38HUTFYZHb"),
    (URL + "?upgrade#notes", "arkham.build", "deck", "yDnrS38HUTFYZHb"),
    ("arkham.build/share/yDnrS38HUTFYZHb", "arkham.build", "deck", "yDnrS38HUTFYZHb"),
    # All-digit ids are ArkhamDB decks that arkham.build displays.
    ("https://arkham.build/deck/view/6380828", "arkhamdb", "deck", "6380828"),
    ("https://arkham.build/decklist/view/55482/some-name", "arkhamdb", "decklist", "55482"),
])
def test_recognized_urls(url, provider, kind, remote_id):
    link = plugin().sync_link(url)
    assert (link["provider"], link["kind"], link["remote_id"]) == (provider, kind, remote_id)


def test_other_arkham_build_pages_are_refused():
    assert plugin().sync_link("https://arkham.build/card/01001") is None
    assert plugin().sync_link("https://arkham.build/deck/view/") is None


def test_import_links_the_deck(client, site):  # noqa: F811
    site[SHARE + "yDnrS38HUTFYZHb"] = build_deck(
        name="Shared Roland", taboo_id=8, xp=5, xp_spent=3, sideSlots={"01030": 1},
        slots={"01000": 1, "01006": 1, "01516": 2},
        meta=json.dumps({"faction_selected": "seeker", "fan_made_content": {"cards": {}}, "hidden_slots": {}}))
    deck = store.load(import_deck(client, URL))
    assert deck.name == "Shared Roland" and deck.identity == "01001"
    assert deck.slots == {"01006": 1, "01016": 2} and deck.side_slots == {"01030": 1}
    assert deck.meta == {"faction_selected": "seeker", "taboo_id": 8,
                         "experience": {"earned": 5, "spent": 3, "adjustment": 0}}
    assert deck.sync["provider"] == "arkham.build" and deck.sync["url"] == URL
    page = client.get(f"/decks/{deck.id}").text
    assert f'<a href="{URL}"' in page and "from arkham.build, as of the last sync" in page


def test_sync_applies_edits_and_follows_shared_upgrades(client, site):  # noqa: F811
    site[SHARE + "yDnrS38HUTFYZHb"] = build_deck()
    deck_id = import_deck(client, URL)
    assert sync.sync_deck(deck_id).message == "Already up to date"

    # Upgraded there, but the new version isn't shared yet.
    site[SHARE + "yDnrS38HUTFYZHb"] = build_deck(next_deck="NewVersion12345")
    result = sync.sync_deck(deck_id)
    assert not result.changed and result.deck.sync["status"] == "ok"

    site[SHARE + "NewVersion12345"] = build_deck("NewVersion12345", slots={"01006": 1, "01017": 2}, version="2.0")
    result = sync.sync_deck(deck_id)
    assert result.changed and "followed the upgrade to deck NewVersion12345" in result.message
    assert store.load(deck_id).slots == {"01006": 1, "01017": 2}


def test_trouble_fetching_an_upgrade_is_an_error_not_a_step_back(client, site, monkeypatch):  # noqa: F811
    site[SHARE + "yDnrS38HUTFYZHb"] = build_deck()
    deck_id = import_deck(client, URL)

    def fetch_json(url):
        if url.endswith("NewVersion12345"):
            raise urllib.error.HTTPError(url, 503, "Unavailable", None, None)
        return build_deck(slots={"01006": 1}, next_deck="NewVersion12345")

    monkeypatch.setattr("tcgnecro.games.ahlcg.deckbuilder.fetch_json", fetch_json)
    result = sync.sync_deck(deck_id)
    assert not result.changed and result.deck.sync["status"] == "error"
    assert store.load(deck_id).slots == {"01006": 1, "01016": 2}


def test_unshared_decks_say_so(client, site):  # noqa: F811
    r = client.post("/decks/import", data={"game": "ahlcg", "source": URL}, follow_redirects=False)
    assert "isn%27t+readable" in r.headers["location"]


def test_fan_made_cards_match_their_imported_versions(client, site):  # noqa: F811
    """arkham.build lists fan-made cards by their original codes; import-fmc
    gives them short ones."""
    uuid = "22ea5204-e5a6-4c88-8001-9503799cb538"
    raw = card("zdm001", "Fan Card", fmc_code=uuid)
    conn = db.connect()
    with conn:
        conn.execute("INSERT INTO cards (game_id, id, title, title_normalized, attrs)"
                     " VALUES ('ahlcg', 'zdm001', 'Fan Card', 'fan card', ?)", (json.dumps(raw),))
    registry._pools.clear()
    site[SHARE + "yDnrS38HUTFYZHb"] = build_deck(slots={"01006": 1, uuid: 2})
    assert store.load(import_deck(client, URL)).slots == {"01006": 1, "zdm001": 2}
