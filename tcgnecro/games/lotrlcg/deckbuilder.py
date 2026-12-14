"""The Lord of the Rings LCG deck builder rules.

From the Rules Reference (deck construction) and RingsDB's own deck
validation (ringsdb.com, app.deck.js), so a deck that's legal there is
legal here:

- A deck has 1 to 3 heroes, which start in play, and a draw deck of at least
  50 cards. Heroes sit in the deck's slots, as on RingsDB, grouped first; the
  hero picked when the deck is made is simply its first hero.
- No two heroes share a name (they're unique). Baggins and Fellowship heroes
  (the Saga's Bilbo and Frodo) don't count toward the three, as on RingsDB, nor
  do RingsDB's "(MotK)" hero cards (the ally Messenger of the King makes a hero).
- At most 3 copies of a card by title across the draw deck, or its deck limit
  ("Limit 1 per deck."). Reprints are one card.
- Contracts, treasures and player objectives with no cost don't count toward
  the 50 (they start in play or out of the game), as on RingsDB.
- Contracts that change deckbuilding are checked (CONTRACTS): Bond of
  Friendship's four heroes, 50 cards and 10 per sphere, Council of the Wise's
  one copy, the hero limits of Messenger of the King, The Grey Wanderer and At
  the End of All Things, Forth, The Three Hunters!'s no allies, The Gifts of
  Galadriel's half allies, half attachments, and Into the West's equal costs.
  RingsDB checks none of these; it dropped its three-hero limit for Bond of
  Friendship instead.

Spheres don't restrict deckbuilding: any card may go in any deck, and you
need resources of its sphere to play it. "Only my heroes' spheres" is a
filter, not a rule.

Import and sync use RingsDB: published decklists through its public API
(/api/public/decklist/N), and shared decks (/deck/view/N, when the owner
shares their decks) from the deck page, which carries the same data. Cards
are found by RingsDB code: every printing's code is in the card's
attrs["ringsdb_codes"] (games/lotrlcg/__init__.py).
"""

import json
import re
import urllib.error
import urllib.request
from pathlib import Path

from tcgnecro.deckbuilder.model import Deck, DeckCard, Pool, Problem, RemoteDeck, Stat
from tcgnecro.deckbuilder.plugin import DeckbuilderPlugin
from tcgnecro.games.lotrlcg import USER_AGENT

RINGSDB = "https://ringsdb.com"

# Hall of Beorn card type -> the deck builder's kind. Anything else (encounter,
# quest and campaign cards) never goes in a deck.
KINDS = {"Hero": "hero", "Ally": "ally", "Attachment": "attachment", "Event": "event",
         "Player_Side_Quest": "side_quest", "Contract": "contract", "Treasure": "treasure",
         "Player_Objective": "objective"}
# Mastery is the community First Age expansion's sphere.
SPHERES = ["leadership", "lore", "spirit", "tactics", "neutral", "baggins", "fellowship", "mastery"]
MAIN_SPHERES = ["leadership", "lore", "spirit", "tactics"]
SPHERE_NAMES = {s: s.title() for s in SPHERES}
# Heroes of these spheres come on top of the three (RingsDB: get_hero_deck(primarySpheresOnly)).
EXTRA_HERO_SPHERES = {"baggins", "fellowship"}
# Kinds that don't count toward the 50 when they have no cost.
SET_ASIDE_KINDS = {"contract", "treasure", "objective"}
MIN_DECK = 50
MAX_HEROES = 3
DEFAULT_COPIES = 3
HAND = 6
# Contracts that change deckbuilding, by name. heroes: most heroes (Bond of
# Friendship: one per sphere); copies: copies by title; exact: draw deck size;
# per_sphere: exactly this many of each main sphere; no_allies; half: half
# allies, half attachments; equal_costs: as many cards of each of these costs.
CONTRACTS = {
    "bond of friendship": {"heroes": 4, "distinct_spheres": True, "exact": 50, "per_sphere": 10, "copies": 2},
    "council of the wise": {"copies": 1},
    "messenger of the king": {"heroes": 2},
    "the grey wanderer": {"heroes": 1},
    "at the end of all things": {"heroes": 2},
    "forth, the three hunters!": {"no_allies": True},
    "the gifts of galadriel": {"half": True},
    "into the west": {"equal_costs": [1, 2, 3, 4, 5]},
}
LIMIT_ONE = re.compile(r"limit (1|one) (copy )?per deck", re.IGNORECASE)


def _number(value) -> int | None:
    """A printed stat: "3" -> 3; "X", "-" and blanks -> None."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


class LotrPlugin(DeckbuilderPlugin):

    # ----- card pool --------------------------------------------------------

    def build_card(self, card_id: str, title: str, raw: dict) -> DeckCard | None:
        kind = KINDS.get(raw.get("type") or "")
        if kind is None:
            return None
        stats = raw.get("stats") or {}
        sphere = (raw.get("sphere") or "").lower()
        if sphere in ("", "none"):
            sphere = "neutral"
        threat = _number(stats.get("ThreatCost")) if kind == "hero" else None
        cost = _number(stats.get("ResourceCost")) if kind != "hero" else None
        limit = raw.get("deck_limit")
        if not isinstance(limit, int) or limit < 1:
            limit = 1 if kind == "hero" or LIMIT_ONE.search(raw.get("text") or "") else DEFAULT_COPIES
        attrs = {
            "name": title,
            "kind": kind,
            "sphere": sphere,
            "cost": cost,
            "threat": threat,
            "willpower": _number(stats.get("Willpower")),
            "attack": _number(stats.get("Attack")),
            "defense": _number(stats.get("Defense")),
            "hit_points": _number(stats.get("HitPoints")),
            "quest_points": _number(stats.get("QuestPoints")),
            "traits": raw.get("traits") or "",
            "keywords": raw.get("keywords") or "",
            "text": raw.get("text") or "",
            "unique": bool(raw.get("is_unique")),
            "pack": raw.get("pack_code"),
            "deck_limit": limit,
            "quantity": raw.get("quantity") or 1,
            # Shown on the row: threat for heroes, cost for the rest.
            "badge": threat if kind == "hero" else (stats.get("ResourceCost") or None),
        }
        return DeckCard(card_id, title, title, attrs, raw)

    def build_pool(self, rows):
        pool = super().build_pool(rows)
        # RingsDB decks name cards by RingsDB code, one per printing.
        for card_id, _, raw in rows:
            if card_id in pool.cards:
                for code in raw.get("ringsdb_codes") or [raw.get("ringsdb_code")]:
                    if code and code not in pool.cards:
                        pool.aliases.setdefault(code, card_id)
        return pool

    def identities(self, pool: Pool) -> list[DeckCard]:
        """Offered as the deck's first hero; start_deck puts it in the slots.
        RingsDB's "(MotK)" heroes are allies made heroes by a contract, not a start."""
        return sorted((c for c in pool.cards.values() if c.get("kind") == "hero"
                       and not (c.raw.get("name") or "").startswith("(MotK)")), key=lambda c: c.name)

    # ----- building ---------------------------------------------------------

    def start_deck(self, deck: Deck, pool: Pool) -> None:
        """The hero picked under New deck becomes the deck's first hero. A
        LOTR deck has no identity card: its heroes are in the slots."""
        if deck.identity:
            deck.set_count(deck.identity, 1)
            deck.identity = None

    def heroes(self, deck: Deck, pool: Pool) -> list[DeckCard]:
        return [c for cid, q in deck.slots.items() if q > 0 and (c := pool.get(cid)) and c.get("kind") == "hero"]

    def _counted_heroes(self, heroes: list[DeckCard]) -> list[DeckCard]:
        """Heroes that count toward the limit: not Baggins or Fellowship heroes,
        nor Messenger of the King's ally (RingsDB's "(MotK)" hero cards)."""
        return [h for h in heroes if h.get("sphere") not in EXTRA_HERO_SPHERES
                and not (h.raw.get("name") or "").startswith("(MotK)")]

    def hero_spheres(self, deck: Deck, pool: Pool) -> set[str]:
        return {h.get("sphere") for h in self.heroes(deck, pool)}

    def toggle_filter(self, key: str, card: DeckCard, deck: Deck, pool: Pool) -> bool:
        if key == "spheres":
            spheres = self.hero_spheres(deck, pool)
            return (not spheres or card.get("kind") == "hero"
                    or card.get("sphere") in spheres or card.get("sphere") == "neutral")
        return super().toggle_filter(key, card, deck, pool)

    def max_copies(self, card: DeckCard, deck: Deck) -> int:
        return int(card.get("deck_limit") or DEFAULT_COPIES)

    # ----- validation -------------------------------------------------------

    def _draw_cards(self, deck: Deck, pool: Pool) -> list[tuple[DeckCard, int]]:
        return [(c, q) for cid, q in deck.slots.items()
                if q > 0 and (c := pool.get(cid)) and c.get("kind") != "hero"]

    def _counts(self, card: DeckCard) -> bool:
        """Does a draw-deck card count toward the 50?"""
        return not (card.get("kind") in SET_ASIDE_KINDS and card.get("cost") is None)

    def deck_size(self, deck: Deck, pool: Pool) -> int:
        return sum(q for c, q in self._draw_cards(deck, pool) if self._counts(c))

    def starting_threat(self, deck: Deck, pool: Pool) -> int:
        """Sum of the heroes' threat. Mirlonde and Folco Boffin lower it in
        play; RingsDB counts that, and so does this."""
        heroes = self.heroes(deck, pool)
        total = sum(h.get("threat") or 0 for h in heroes)
        names = {h.raw.get("name") for h in heroes}
        for h in heroes:
            if "MotK" in h.name:
                continue
            if "Mirlonde" in names and h.get("sphere") == "lore":
                total -= 1
            if "Folco Boffin" in names and "Hobbit." in h.get("traits"):
                total -= 1
        return total

    def validate(self, deck: Deck, pool: Pool) -> list[Problem]:
        problems = []
        unknown = [cid for cid in {**deck.slots, **deck.side_slots} if pool.get(cid) is None]
        if unknown:
            problems.append(Problem(f"Unknown cards: {', '.join(sorted(unknown))}", card_ids=unknown))

        heroes = self.heroes(deck, pool)
        main = self._counted_heroes(heroes)
        contracts = self.contracts(deck, pool)
        rules: dict = {}
        for _, rule in contracts:
            rules |= rule
        most = rules.get("heroes", MAX_HEROES)
        if not heroes:
            problems.append(Problem("Choose at least one hero"))
        elif len(main) > most:
            why = f" with {contracts[0][0].raw.get('name')}" if "heroes" in rules else ""
            problems.append(Problem(f"{len(main)} heroes; a deck has at most {most}{why}",
                                    card_ids=[h.id for h in main]))
        if rules.get("distinct_spheres") and len({h.get("sphere") for h in main}) < len(main):
            problems.append(Problem("Bond of Friendship: each hero must be from a different sphere",
                                    card_ids=[h.id for h in main]))
        for h in heroes:
            if deck.slots.get(h.id, 0) > 1:
                problems.append(Problem(f"{h.name} is a hero; one copy only", card_ids=[h.id]))
        by_name: dict[str, list[DeckCard]] = {}
        for h in heroes:
            by_name.setdefault(h.raw.get("name") or h.name, []).append(h)
        for name, same in by_name.items():
            if len(same) > 1:
                problems.append(Problem(f"Two heroes named {name}; heroes are unique",
                                        card_ids=[h.id for h in same]))

        size = self.deck_size(deck, pool)
        if size < MIN_DECK:
            problems.append(Problem(f"Draw deck has {size} cards; it needs at least {MIN_DECK}"))

        problems += self._contract_problems(deck, pool, rules)

        # Copies by title, across different cards that share one (the Core Set
        # and Over Hill and Under Hill Gandalf allies), each limited by the
        # strictest deck limit among them, as RingsDB does.
        titles: dict[str, list[tuple[DeckCard, int]]] = {}
        for card, qty in self._draw_cards(deck, pool):
            titles.setdefault((card.raw.get("name") or card.name).lower(), []).append((card, qty))
        for same in titles.values():
            copies = sum(q for _, q in same)
            limit = min([self.max_copies(c, deck) for c, _ in same] + [rules.get("copies", DEFAULT_COPIES)])
            if copies > limit:
                name = same[0][0].raw.get("name") or same[0][0].name
                problems.append(Problem(f"{copies} copies of {name} (limit {limit})",
                                        card_ids=[c.id for c, _ in same]))
        return problems

    def contracts(self, deck: Deck, pool: Pool) -> list[tuple[DeckCard, dict]]:
        """The deck's contracts that change deckbuilding, with their rules."""
        out = []
        for card, _ in self._draw_cards(deck, pool):
            rule = CONTRACTS.get((card.raw.get("name") or "").replace("’", "'").lower())
            if card.get("kind") == "contract" and rule:
                out.append((card, rule))
        return out

    def _contract_problems(self, deck: Deck, pool: Pool, rules: dict) -> list[Problem]:
        problems = []
        cards = [(c, q) for c, q in self._draw_cards(deck, pool) if self._counts(c)]
        size = sum(q for _, q in cards)
        if "exact" in rules and size != rules["exact"]:
            problems.append(Problem(f"Bond of Friendship: the deck must be exactly {rules['exact']} cards ({size})"))
        if "per_sphere" in rules:
            counts = {s: sum(q for c, q in cards if c.get("sphere") == s) for s in MAIN_SPHERES}
            off = {s: n for s, n in counts.items() if n != rules["per_sphere"]}
            if off:
                problems.append(Problem(f"Bond of Friendship: exactly {rules['per_sphere']} cards of each sphere ("
                                        + ", ".join(f"{SPHERE_NAMES[s]} {n}" for s, n in counts.items()) + ")"))
        if rules.get("no_allies"):
            allies = [c.id for c, _ in cards if c.get("kind") == "ally"]
            if allies:
                problems.append(Problem("Forth, The Three Hunters!: the deck can't include allies", card_ids=allies))
        if rules.get("half"):
            allies = sum(q for c, q in cards if c.get("kind") == "ally")
            attachments = sum(q for c, q in cards if c.get("kind") == "attachment")
            if allies != attachments or allies + attachments != size:
                problems.append(Problem(f"The Gifts of Galadriel: the deck must be half allies, half attachments "
                                        f"({allies} allies, {attachments} attachments, {size} cards)"))
        if rules.get("equal_costs"):
            counts = {n: sum(q for c, q in cards if c.get("cost") == n) for n in rules["equal_costs"]}
            if len(set(counts.values())) > 1:
                problems.append(Problem("Into the West: as many cards of each cost from 1 to 5 ("
                                        + ", ".join(f"cost {n}: {k}" for n, k in counts.items()) + ")"))
        return problems

    # ----- statistics -----------------------------------------------------------

    def stats(self, deck: Deck, pool: Pool) -> list[Stat]:
        heroes = self.heroes(deck, pool)
        size = self.deck_size(deck, pool)
        cards = self._draw_cards(deck, pool)
        costs = [c.get("cost") for c, q in cards for _ in range(q) if c.get("cost") is not None]
        main = self._counted_heroes(heroes)
        return [
            Stat("Heroes", f"{len(heroes)}", 1 <= len(main) <= MAX_HEROES,
                 title=", ".join(h.name for h in heroes) or None),
            Stat("Threat", str(self.starting_threat(deck, pool)), title="Starting threat"),
            Stat("Cards", f"{size} / {MIN_DECK}", size >= MIN_DECK, title="Draw deck, heroes not counted"),
            Stat("Avg cost", f"{sum(costs) / len(costs):.1f}" if costs else "–",
                 title="Average printed cost (X costs left out)"),
        ]

    def draw_deck(self, deck: Deck, pool: Pool) -> list[tuple[DeckCard, int, bool]]:
        """Heroes start in play, and uncosted contracts and the like are set aside."""
        return [(c, q, False) for c, q in self._draw_cards(deck, pool) if self._counts(c)]

    def hand_size(self, deck: Deck, pool: Pool) -> int:
        return self.config.draws.hand if self.config.draws else HAND

    # ----- display ----------------------------------------------------------

    def built_around(self, deck: Deck, pool: Pool) -> str:
        return ", ".join(h.raw.get("name") or h.name for h in self.heroes(deck, pool))

    def subtitle(self, card: DeckCard) -> str:
        return card.get("traits") or ""

    def detail_fields(self, card: DeckCard) -> list[tuple[str, str]]:
        raw = card.raw
        stats = raw.get("stats") or {}
        figures = " / ".join(f"{label} {stats[key]}" for key, label in (
            ("Willpower", "WIL"), ("Attack", "ATK"), ("Defense", "DEF"), ("HitPoints", "HP"))
            if stats.get(key) not in (None, ""))
        fields = [
            ("Type", (raw.get("type") or "").replace("_", " ")),
            ("Sphere", SPHERE_NAMES.get(card.get("sphere"), (raw.get("sphere") or ""))),
            ("Threat" if card.get("kind") == "hero" else "Cost",
             str(stats.get("ThreatCost" if card.get("kind") == "hero" else "ResourceCost") or "")),
            ("Stats", figures),
            ("Quest points", str(stats.get("QuestPoints") or "")),
            ("Traits", raw.get("traits") or ""),
            ("Keywords", raw.get("keywords") or ""),
            ("Deck limit", str(card.get("deck_limit")) if card.get("kind") != "hero" else ""),
            ("Pack", f"{raw.get('pack_name') or raw.get('pack_code')}"
             + (f" #{raw['position']}" if raw.get("position") is not None else "")),
            ("RingsDB", ", ".join(raw.get("ringsdb_codes") or [])),
        ]
        return [(k, v) for k, v in fields if v]

    # ----- import / sync (RingsDB) --------------------------------------------

    def sync_link(self, source: str) -> dict | None:
        source = (source or "").strip()
        if m := re.search(r"ringsdb\.com/decklist/(?:view/)?(\d+)", source):
            kind, remote_id = "decklist", m.group(1)
        elif m := re.search(r"ringsdb\.com/deck/(?:view/)?(\d+)", source):
            kind, remote_id = "deck", m.group(1)
        elif source.isdigit():
            kind, remote_id = "decklist", source
        else:
            return None
        return {"provider": "ringsdb", "provider_name": "RingsDB", "kind": kind, "remote_id": remote_id}

    def fetch_remote(self, link: dict, pool: Pool) -> RemoteDeck:
        kind, remote_id = link["kind"], str(link["remote_id"])
        data = self._fetch(kind, remote_id)
        return self._remote_from(data, kind, pool)

    def _fetch(self, kind: str, remote_id: str) -> dict:
        """A decklist from the public API, or a shared deck from its page
        (RingsDB has no public API for decks; the page embeds the same JSON)."""
        unreadable = ValueError(f"RingsDB {kind} {remote_id} isn't readable "
                                + ("(private, or its owner doesn't share their decks?)" if kind == "deck"
                                   else "(unpublished or deleted?)"))
        url = (f"{RINGSDB}/api/public/decklist/{remote_id}" if kind == "decklist"
               else f"{RINGSDB}/deck/view/{remote_id}")
        try:
            body = fetch_text(url)
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                raise unreadable from None
            raise
        data = json.loads(body) if kind == "decklist" else deck_from_page(body)
        if not isinstance(data, dict) or "slots" not in data:
            raise unreadable
        return data

    def _remote_from(self, data: dict, kind: str, pool: Pool) -> RemoteDeck:
        def normalize(slots) -> dict[str, int]:
            out: dict[str, int] = {}
            for code, qty in (slots or {}).items() if isinstance(slots, dict) else []:
                cid = pool.resolve(str(code))
                out[cid] = out.get(cid, 0) + int(qty)
            return out

        slots = normalize(data.get("slots"))
        for code, qty in normalize(data.get("heroes")).items():   # already in slots, normally
            slots.setdefault(code, qty)
        path = "decklist/view" if kind == "decklist" else "deck/view"
        return RemoteDeck(
            name=data.get("name") or "Imported deck",
            identity=None,
            slots=slots,
            side_slots=normalize(data.get("sideslots")),
            meta={},
            remote_id=str(data["id"]),
            url=f"{RINGSDB}/{path}/{data['id']}",
            kind=kind,
            version=str(data["version"]) if data.get("version") else None,
            updated=data.get("date_update"),
            notes=data.get("description_md") or "",
        )

    def import_deck(self, source: str, pool: Pool) -> Deck:
        """RingsDB decklist or shared deck URL (or a decklist's id), as a one-off copy."""
        link = self.sync_link(source)
        if link is None:
            raise ValueError("Paste a RingsDB decklist or deck URL")
        remote = self.fetch_remote(link, pool)
        return Deck(id="", game=self.game_id, name=remote.name, slots=remote.slots,
                    side_slots=remote.side_slots, notes=remote.notes, source=source.strip())


def fetch_text(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8")


_DECK_INIT = re.compile(r"app\.deck\s*&&\s*app\.deck\.init\(")


def deck_from_page(html: str) -> dict | None:
    """The deck JSON a RingsDB deck page passes to app.deck.init(...)."""
    m = _DECK_INIT.search(html)
    if not m:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html, m.end())
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


PLUGIN = LotrPlugin("lotrlcg", Path(__file__).with_name("deckbuilder.toml"))
