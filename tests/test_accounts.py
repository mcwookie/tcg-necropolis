"""Profiles, sign-in and deck ownership."""

import re

import pytest
from fastapi.testclient import TestClient

from tcgnecro import users
from tcgnecro.cli import main as cli
from tcgnecro.deckbuilder import store
from tcgnecro.deckbuilder.model import Deck


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TCGNECRO_DATA", str(tmp_path))
    users._cache = None
    yield tmp_path
    users._cache = None


@pytest.fixture
def app(data):
    from tcgnecro.web import app
    return app


def sign_in(app, name):
    client = TestClient(app)
    client.post("/login", data={"user_id": users.by_name(name).id})
    return client


# ----- profiles ----------------------------------------------------------------

def test_first_profile_is_admin_and_claims_old_decks(data):
    store.save(Deck(id="old1", game="ahlcg", name="Before profiles"))
    alice = users.create("Alice")
    bob = users.create("Bob")
    assert alice.is_admin and not bob.is_admin
    assert store.load("old1").owner == alice.id


def test_names_are_unique_and_last_admin_is_kept(data):
    alice = users.create("Alice")
    with pytest.raises(users.UserError):
        users.create("alice ")
    with pytest.raises(users.UserError):
        users.remove(alice.id)


def test_removing_a_profile_hands_its_decks_on(data):
    users.create("Alice")
    bob = users.create("Bob")
    store.save(Deck(id="d1", game="ahlcg", name="Bob's", owner=bob.id))
    with pytest.raises(users.UserError, match="owns 1 deck"):
        users.remove(bob.id)
    assert users.remove(bob.id, decks_to=users.by_name("Alice").id) == 1
    assert store.load("d1").owner == users.by_name("Alice").id


def test_cli_user_commands(data, capsys):
    cli(["user", "add", "Alice"])
    cli(["user", "add", "Bob", "--email", "bob@example.com"])
    cli(["user", "rename", "Bob", "Robert"])
    cli(["user", "admin", "Robert"])
    cli(["user", "list"])
    out = capsys.readouterr().out
    assert "Robert" in out and "bob@example.com" in out
    assert users.by_name("Robert").is_admin


def test_format_1_decks_load_without_owner(data):
    deck = Deck.from_json({"id": "x", "game": "ahlcg", "name": "old", "format": 1})
    assert deck.owner is None and deck.visibility == "private"


# ----- sign-in -----------------------------------------------------------------

def test_everything_requires_sign_in(app):
    client = TestClient(app)
    r = client.get("/decks", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login?next=%2Fdecks"
    r = client.get("/decks", headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.headers["HX-Redirect"].startswith("/login")
    assert client.get("/static/app.css").status_code == 200
    assert "Create the first profile" in client.get("/login").text


def test_setup_then_picker_then_sign_out(app):
    client = TestClient(app)
    client.post("/login/setup", data={"name": "Alice"})
    assert "Alice" in client.get("/decks").text
    assert client.post("/login/setup", data={"name": "Mallory"}).status_code == 403
    client.post("/logout")
    assert client.get("/decks", follow_redirects=False).status_code == 303
    page = client.get("/login").text
    assert "Who's using" in page and "Alice" in page


def test_next_redirect_stays_on_site(app):
    users.create("Alice")
    client = TestClient(app)
    r = client.post("/login", data={"user_id": users.by_name("Alice").id, "next": "//evil.example"},
                    follow_redirects=False)
    assert r.headers["location"] == "/"


def test_only_admins_add_profiles(app):
    users.create("Alice")
    users.create("Bob")
    bob = sign_in(app, "Bob")
    assert bob.post("/profile/users", data={"name": "Eve"}).status_code == 403
    alice = sign_in(app, "Alice")
    alice.post("/profile/users", data={"name": "Carol"})
    assert users.by_name("Carol") is not None


# ----- deck ownership ------------------------------------------------------------

def test_private_shared_and_copy(app):
    alice_id = users.create("Alice").id
    users.create("Bob")
    store.save(Deck(id="a1", game="ahlcg", name="Alice's deck", owner=alice_id, slots={"01016": 2}))
    alice, bob = sign_in(app, "Alice"), sign_in(app, "Bob")

    # Private: Bob can't see it at all, not even that it exists.
    assert bob.get("/decks/a1/export.json").status_code == 404
    assert bob.post("/decks/a1/copy").status_code == 404

    # Shared: Bob can read and copy, not change.
    store.update("a1", lambda d: setattr(d, "visibility", "shared"))
    assert bob.get("/decks/a1/export.json").status_code == 200
    assert bob.post("/decks/a1/slots/01016?delta=-1").status_code == 403
    assert bob.post("/decks/a1/meta", data={"name": "Mine now"}).status_code == 403
    assert bob.post("/decks/a1/delete").status_code == 403
    r = bob.post("/decks/a1/copy", follow_redirects=False)
    copy = store.load(r.headers["location"].split("/")[2])
    assert copy.owner == users.by_name("Bob").id and copy.visibility == "private"
    assert copy.slots == {"01016": 2}

    # A copy is a fresh, unarchived deck even when the original is archived.
    store.update("a1", lambda d: setattr(d, "archived", "2026-01-01T00:00:00+00:00"))
    r = alice.post("/decks/a1/copy", follow_redirects=False)
    mine = store.load(r.headers["location"].split("/")[2])
    assert mine.archived is None and mine.name == "Alice's deck (copy)" and mine.slots == {"01016": 2}
    store.update("a1", lambda d: setattr(d, "archived", None))

    # The owner can change visibility; nonsense values are ignored.
    alice.post("/decks/a1/meta", data={"visibility": "public-ish"})
    assert store.load("a1").visibility == "shared"
    store.update("a1", lambda d: setattr(d, "visibility", "private"))
    assert bob.get("/decks/a1/export.json").status_code == 404


def test_admins_do_not_see_private_decks(app):
    users.create("Alice")                       # admin
    bob_id = users.create("Bob").id
    store.save(Deck(id="b1", game="ahlcg", name="Bob's", owner=bob_id))
    assert sign_in(app, "Alice").get("/decks/b1/export.json").status_code == 404


def test_time_zone_preference(app):
    users.create("Alice")
    alice = sign_in(app, "Alice")
    store.save(Deck(id="t1", game="ahlcg", name="Timed", owner=users.by_name("Alice").id))

    page = alice.get("/profile").text
    assert "Automatic: this device's time zone" in page and ">America/New_York<" in page
    assert alice.post("/profile", data={"name": "Alice", "timezone": "Mars/Olympus"},
                      follow_redirects=False).headers["location"].startswith("/profile?error=")
    alice.post("/profile", data={"name": "Alice", "timezone": "America/New_York"})
    assert users.by_name("Alice").prefs["timezone"] == "America/New_York"

    decks = alice.get("/decks").text
    assert 'data-tz="America/New_York"' in decks
    # Saving stamps the deck with the current time; it's rendered in New York time.
    assert re.search(r'<time datetime="[^"]+" data-fmt="datetime">\d{4}-\d\d-\d\d \d\d:\d\d E[DS]T</time>', decks)

    alice.post("/profile", data={"name": "Alice", "timezone": ""})     # back to automatic
    assert "timezone" not in users.by_name("Alice").prefs
    assert 'data-tz=""' in alice.get("/decks").text


def test_theme_preference(app):
    users.create("Alice")
    users.update(users.by_name("Alice").id, can_proxy=True)    # to see /proxies
    alice = sign_in(app, "Alice")
    page = alice.get("/profile").text
    assert "Automatic: follow this device" in page and "data-theme" not in page

    assert alice.post("/profile", data={"name": "Alice", "theme": "neon"},
                      follow_redirects=False).headers["location"].startswith("/profile?error=")
    alice.post("/profile", data={"name": "Alice", "theme": "dark", "timezone": "America/New_York"})
    prefs = users.by_name("Alice").prefs
    assert prefs["theme"] == "dark" and prefs["timezone"] == "America/New_York"
    for path in ("/profile", "/decks", "/proxies", "/"):
        assert '<html lang="en" data-theme="dark">' in alice.get(path).text, path
    assert '<option value="dark" selected>' in alice.get("/profile").text

    alice.post("/profile", data={"name": "Alice", "theme": "light"})
    assert users.by_name("Alice").prefs["theme"] == "light"
    assert "timezone" not in users.by_name("Alice").prefs     # the form sent none: automatic
    assert 'data-theme="light"' in alice.get("/decks").text

    alice.post("/profile", data={"name": "Alice"})               # back to automatic
    assert "theme" not in users.by_name("Alice").prefs
    assert "data-theme" not in alice.get("/decks").text


def test_archive_hides_and_unarchive_restores(app):
    alice_id = users.create("Alice").id
    bob_id = users.create("Bob").id
    store.save(Deck(id="keep1", game="ahlcg", name="Keeper", owner=alice_id))
    store.save(Deck(id="old1", game="ahlcg", name="Old one", owner=alice_id, visibility="shared"))
    alice, bob = sign_in(app, "Alice"), sign_in(app, "Bob")

    # Only the owner can archive; it goes back to the list it came from.
    assert bob.post("/decks/old1/archive").status_code == 403
    r = alice.post("/decks/old1/archive", data={"next": "/decks?game=ahlcg"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/decks?game=ahlcg"
    assert store.load("old1").archived
    # Nothing outside the deck pages is accepted as a place to go back to.
    r = alice.post("/decks/old1/archive", data={"next": "https://evil.example/"}, follow_redirects=False)
    assert r.headers["location"] == "/decks"

    # Hidden from the deck list (owner and shared) until "Show archived".
    page = alice.get("/decks").text
    assert "Keeper" in page and "Old one" not in page and "Show archived decks (1)" in page
    page = alice.get("/decks?archived=1").text
    assert "Old one" in page and "Unarchive" in page and "Hide archived decks" in page
    assert "Old one" not in bob.get("/decks").text
    assert "Old one" not in bob.get("/decks?archived=1").text
    # Still reachable directly, with a way back.
    assert "Unarchive" in alice.get("/decks/old1").text

    # Unarchive brings it back.
    assert bob.post("/decks/old1/unarchive").status_code == 403
    alice.post("/decks/old1/unarchive")
    assert store.load("old1").archived is None
    assert "Old one" in alice.get("/decks").text
    assert "Show archived" not in alice.get("/decks").text
