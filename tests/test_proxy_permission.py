"""Proxy printing is off until an admin turns it on for a profile. Without it,
the routes are 404s and no page mentions proxies or printing."""

import json
import re

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from tcgnecro import collections, db, users
from tcgnecro.cli import main as cli
from tcgnecro.deckbuilder import registry, store
from tcgnecro.deckbuilder.model import Deck
from tcgnecro.games import Card, CardVersion, Catalog, Pack
from tests.test_accounts import sign_in
from tests.test_deckbuilder import ROLAND, card
from tests.test_marvel_deckbuilder import RAW, build, printed_cards, with_back_types


@pytest.fixture
def app(tmp_path, monkeypatch):
    """Arkham and Marvel with scans; Alice is the admin, Bob a member."""
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    users._cache = None
    registry._pools.clear()
    conn = db.connect()
    ahlcg = Catalog("ahlcg", "Arkham", packs=[Pack("core", "Core Set", "2016")])
    ahlcg.cards = [Card("01001", "Roland Banks", "player", ROLAND),
                   Card("01016", "Machete", "player", card("01016", "Machete", traits="Item. Weapon. Melee."))]
    ahlcg.versions = [CardVersion("01001", "core", 1), CardVersion("01016", "core", 16)]
    db.store_catalog(conn, ahlcg)
    marvel = Catalog("marvel_champions", "Marvel Champions", packs=[Pack("core", "Core Set", "2019")])
    marvel.cards, marvel.versions = build(printed_cards(with_back_types(RAW)))
    db.store_catalog(conn, marvel)
    for game, name in (("ahlcg", "01016@core.png"), ("marvel_champions", "01040@core.png")):
        folder = tmp_path / "collections" / game / "scans"
        folder.mkdir(parents=True)
        Image.new("RGB", (630, 880), "gray").save(folder / name)
    collections.reindex(conn, warn=lambda _: None)
    conn.close()
    users.create("Alice")
    bob = users.create("Bob").id
    store.save(Deck(id="ah", game="ahlcg", name="Roland", owner=bob, identity="01001", slots={"01016": 2}))
    store.save(Deck(id="mc", game="marvel_champions", name="Spidey", owner=bob, identity="01001a",
                    slots={"01040": 1}, meta={"print": "deck"}))
    from tcgnecro.web import app
    yield app
    registry._pools.clear()
    users._cache = None


BODY = {"game": "ahlcg", "decklist": "Machete"}
ROUTES = [
    ("GET", "/proxies?game=ahlcg", {}),
    ("GET", "/api/games/ahlcg", {}),
    ("GET", "/api/games/ahlcg/packs/core/cards", {}),
    ("POST", "/api/parse", {"json": BODY}),
    ("POST", "/api/resolve", {"json": BODY}),
    ("POST", "/api/pdf", {"json": BODY}),
    ("GET", "/games/ahlcg/cards/print-list?f=1", {}),
    ("POST", "/decks/ah/pdf", {"data": {"page_size": "letter"}}),
]
PAGES = ["/", "/games/ahlcg", "/games/marvel_champions", "/collection/ahlcg", "/decks", "/decks?game=ahlcg",
         "/decks/ah", "/decks/ah/edit", "/decks/ah/cards", "/decks/ah/card/01016", "/decks/ah/simulate",
         "/decks/mc", "/decks/mc/edit", "/games/ahlcg/cards", "/games/ahlcg/cards/list?f=1",
         "/games/ahlcg/cards/01016", "/profile"]
MENTION = re.compile(r"prox(y|ies)|\bprint(er|ing)?\b|\bPDF\b", re.I)


def allow(name, on=True):
    users.update(users.by_name(name).id, can_proxy=on)


def test_off_by_default_even_for_the_first_admin(app):
    assert not users.by_name("Alice").can_proxy and not users.by_name("Bob").can_proxy


def test_profiles_saved_before_the_setting_have_it_off(app):
    data = json.loads(users.users_file().read_text())
    for u in data["users"]:
        del u["can_proxy"]
    users.users_file().write_text(json.dumps(data))
    users._cache = None
    assert not any(u.can_proxy for u in users.list_users())


@pytest.mark.parametrize("method,path,body", ROUTES, ids=[r[1] for r in ROUTES])
def test_routes_do_not_exist_without_it(app, method, path, body):
    bob = sign_in(app, "Bob")
    r = bob.request(method, path, **body)
    assert r.status_code == 404 and r.json() == bob.get("/no-such-page").json()
    allow("Bob")
    assert bob.request(method, path, **body).status_code == 200
    allow("Bob", False)                                        # takes effect at once, both ways
    assert bob.request(method, path, **body).status_code == 404


@pytest.mark.parametrize("path", PAGES)
def test_no_page_mentions_it_without_it(app, path):
    r = sign_in(app, "Bob").get(path)
    assert r.status_code == 200
    assert not (m := MENTION.search(r.text)), r.text[max(0, m.start() - 80):m.end() + 80]


def test_pages_offer_it_with_it(app):
    allow("Bob")
    bob = sign_in(app, "Bob")
    assert "print proxies" in bob.get("/").text
    game = bob.get("/games/ahlcg").text
    assert "Open the proxy printer" in game and "and proxy printer can" in game
    for path in ("/decks/ah", "/decks/ah/edit"):
        page = bob.get(path).text
        assert ">Print proxies</button>" in page and '<dialog id="print">' in page and "won't print" in page
    assert 'name="print"' in bob.get("/decks/mc/edit").text
    assert "print-these" in bob.get("/games/ahlcg/cards").text


def test_deck_panel_fragments_and_the_print_choice(app):
    bob = sign_in(app, "Bob")
    panel = bob.post("/decks/mc/meta", data={"print": "encounter", "notes": "hi"}).text
    assert not MENTION.search(panel)
    deck = store.load("mc")
    assert deck.notes == "hi" and deck.meta["print"] == "deck"
    allow("Bob")
    bob.post("/decks/mc/meta", data={"print": "encounter"})
    assert store.load("mc").meta["print"] == "encounter"


def test_no_generated_api_docs(app):
    bob = sign_in(app, "Bob")
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert bob.get(path).status_code == 404


def test_only_admins_change_it(app):
    alice, bob = sign_in(app, "Alice"), sign_in(app, "Bob")
    bob_id, alice_id = users.by_name("Bob").id, users.by_name("Alice").id

    assert bob.post(f"/profile/users/{bob_id}/proxies", data={"enabled": "true"}).status_code == 403
    bob.post("/profile", data={"name": "Bob", "can_proxy": "true", "enabled": "true"})   # his own form ignores it
    assert bob.post("/profile/users", data={"name": "Eve", "can_proxy": "true"}).status_code == 403
    assert not users.by_name("Bob").can_proxy

    page = alice.post(f"/profile/users/{bob_id}/proxies", data={"enabled": "true"}).text
    assert "Proxy printing is on for Bob" in page and "Turn proxy printing off for Bob" in page
    assert users.by_name("Bob").can_proxy and not users.by_name("Alice").can_proxy
    bob.post("/profile", data={"name": "Bob", "theme": "dark"})      # saving his own settings keeps it
    assert users.by_name("Bob").can_proxy
    alice.post(f"/profile/users/{bob_id}/proxies", data={"enabled": "false"})
    assert not users.by_name("Bob").can_proxy

    alice.post(f"/profile/users/{alice_id}/proxies", data={"enabled": "true"})   # admins can include themselves
    assert users.by_name("Alice").can_proxy
    assert "No such profile" in alice.post("/profile/users/nope/proxies", data={"enabled": "true"}).text


def test_adding_a_profile_with_it(app):
    alice = sign_in(app, "Alice")
    alice.post("/profile/users", data={"name": "Carol", "can_proxy": "true"})
    alice.post("/profile/users", data={"name": "Dan"})
    assert users.by_name("Carol").can_proxy and not users.by_name("Dan").can_proxy


def test_command_line(app, capsys):
    cli(["user", "proxies", "Bob"])
    assert users.by_name("Bob").can_proxy
    cli(["user", "proxies", "Bob", "--off"])
    assert not users.by_name("Bob").can_proxy
    cli(["user", "add", "Carol", "--proxies"])
    assert users.by_name("Carol").can_proxy
    assert "on for Bob" in capsys.readouterr().out


def test_signed_out_people_are_sent_to_sign_in(app):
    r = TestClient(app).get("/proxies", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
