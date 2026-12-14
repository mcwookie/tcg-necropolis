"""DeckbuilderPlugin: the base class a game subclasses to get a deck builder.

Only `build_card` must be implemented. Every other hook has a default that
gives a plain "pick any cards, up to N copies" builder, so a new game can
start minimal and grow rules over time. Hooks receive the deck and the pool
explicitly; plugins should keep no per-deck state of their own.
"""

from pathlib import Path

from markupsafe import Markup

from tcgnecro.deckbuilder import markup
from tcgnecro.deckbuilder.config import GameConfig
from tcgnecro.deckbuilder.model import (MAIN, Action, Deck, DeckCard, Pool, Problem, RemoteDeck, Section,
                                       Selection, Stat)


class DeckbuilderPlugin:
    def __init__(self, game_id: str, config_path: Path):
        self.game_id = game_id
        self.config = GameConfig.load(config_path)

    # ----- card pool --------------------------------------------------------

    def build_card(self, card_id: str, title: str, raw: dict) -> DeckCard | None:
        """Turn one catalog card (its `attrs` from the catalog, as `raw`) into a
        DeckCard, or return None if it can never go in a deck (e.g. encounter
        cards). Fill DeckCard.attrs with whatever keys deckbuilder.toml uses."""
        raise NotImplementedError

    def build_pool(self, rows: list[tuple[str, str, dict]]) -> Pool:
        """Build the pool from (card_id, title, raw) rows. Override to add
        aliases (e.g. reprints that should count as their original)."""
        cards = {}
        for card_id, title, raw in rows:
            card = self.build_card(card_id, title, raw)
            if card:
                cards[card.id] = card
        return Pool(cards)

    def deck_pool(self, deck: Deck, pool: Pool) -> Pool:
        """The pool as this deck sees it. Override when a deck's choices change
        the cards themselves (Arkham taboo lists). The web routes call this
        once per request so the card list, details and +/- limits show the
        changed cards; hooks may call it again, so it should be cheap and
        return its argument unchanged when it is already this deck's view."""
        return pool

    def identities(self, pool: Pool) -> list[DeckCard]:
        """Cards a deck can be built around. Default: none."""
        return []

    # ----- building ---------------------------------------------------------

    def start_deck(self, deck: Deck, pool: Pool) -> None:
        """Called once when a deck is created with its identity set: add any
        cards the identity requires, set default selections, etc."""

    def selections(self, deck: Deck, pool: Pool) -> list[Selection]:
        """Choices the player makes for this deck (shown as dropdowns)."""
        return []

    def is_legal(self, card: DeckCard, deck: Deck, pool: Pool) -> bool:
        """Could this card go in this deck at all? Drives the "legal cards
        only" filter. Copy limits and per-option limits are not considered
        here; validate() reports those."""
        return True

    def toggle_filter(self, key: str, card: DeckCard, deck: Deck, pool: Pool) -> bool:
        """Interpret a `type = "toggle"` filter that is switched on. The key
        "legal" is understood by default; override for game-specific toggles."""
        if key == "legal":
            return self.is_legal(card, deck, pool)
        return True

    def max_copies(self, card: DeckCard, deck: Deck) -> int:
        """Upper bound for the + button."""
        return int(card.get("deck_limit") or self.config.default_copies)

    # ----- sections (games whose decks have several parts) -------------------

    def sections(self) -> list[Section]:
        """Parts of a deck besides the main one, e.g. MECCG's location deck,
        sideboard and pool. Default: none, so a deck is just its main part."""
        return []

    def main_label(self) -> str:
        """What the main part is called when a game has sections."""
        return "Deck"

    def allowed_in(self, card: DeckCard, section: str) -> bool:
        """Can this card go in this section at all (MAIN for the main part)?"""
        return True

    def section_limit(self, card: DeckCard, deck: Deck, section: str) -> int:
        """Upper bound for the + button in one section. Default: the card's
        max_copies, less any copies in the deck's other parts."""
        elsewhere = sum(q for cid, q in deck.all_counts().items() if cid == card.id) - deck.count(card.id, section)
        return max(0, self.max_copies(card, deck) - elsewhere)

    def validate(self, deck: Deck, pool: Pool) -> list[Problem]:
        problems = []
        for card_id, qty in deck.slots.items():
            card = pool.get(card_id)
            if card is None:
                problems.append(Problem(f"Unknown card {card_id}", card_ids=[card_id]))
            elif qty > self.max_copies(card, deck):
                problems.append(Problem(f"Too many copies of {card.name}", card_ids=[card_id]))
        return problems

    def stats(self, deck: Deck, pool: Pool) -> list[Stat]:
        return [Stat("Cards", str(deck.total()))]

    def draw_deck(self, deck: Deck, pool: Pool) -> list[tuple[DeckCard, int, bool]]:
        """The cards shuffled into the deck you draw from, for the deck page's
        Draw odds: (card, copies, redrawn), where redrawn means a copy that
        comes up in the opening hand is set aside, replaced and shuffled back
        (Arkham weaknesses). The default is the deck's main part as it is."""
        return [(card, qty, False) for cid, qty in deck.slots.items() if qty > 0 and (card := pool.get(cid))]

    def hand_size(self, deck: Deck, pool: Pool) -> int:
        """Opening hand size, for Draw odds."""
        return self.config.draws.hand if self.config.draws else 0

    def actions(self, deck: Deck, pool: Pool) -> list[Action]:
        """Extra buttons on the deck page."""
        return []

    def run_action(self, key: str, deck: Deck, pool: Pool) -> str | None:
        """Handle an Action. Returns a message to show, or None."""
        raise KeyError(key)

    # ----- simulation (deckbuilder/simulate.py, docs/SIMULATOR.md) ------------

    def sim_settings(self, deck: Deck, pool: Pool) -> list:
        """Fields for the deck's Simulate page (simulate.SimSetting). An empty
        list, the default, means this game has no simulator and the deck page
        shows no Simulate button."""
        return []

    def simulate(self, deck: Deck, pool: Pool, values: dict):
        """Play the deck many times with these setting values and return a
        simulate.SimReport. Runs in a worker thread; keep it to a few seconds
        (cap the number of runs in sim_settings)."""
        raise NotImplementedError(f"Simulation isn't supported for {self.game_id}")

    # ----- display ----------------------------------------------------------

    def group_of(self, card: DeckCard) -> str:
        """Which heading a card sits under in the deck list."""
        return str(card.get(self.config.group_field) or "other")

    def row_color(self, card: DeckCard) -> str | None:
        field = self.config.color_field
        value = card.get(field) if field else None
        if isinstance(value, list):
            value = value[0] if value else None
        return self.config.colors.get(value) if value else None

    def built_around(self, deck: Deck, pool: Pool) -> str:
        """What deck lists show the deck is built around. Default: the identity's name."""
        card = pool.get(deck.identity) if deck.identity else None
        return card.name if card else ""

    def subtitle(self, card: DeckCard) -> str:
        field = self.config.subtitle_field
        return str(card.get(field) or "") if field else ""

    def badges(self, card: DeckCard) -> list[tuple[str, str]]:
        """(text, tooltip) pairs shown on a card row."""
        out = []
        for badge in self.config.badges:
            value = card.get(badge.field)
            if value is not None and value != "":
                out.append((badge.format.format(value), badge.title))
        return out

    def render_text(self, text: str | None) -> Markup:
        return markup.render(text or "", self.config.icons, self.game_id)

    def row_icons(self, card: DeckCard) -> list[tuple[str, str, str]]:
        """(icon name, title, extra CSS class) drawn on the card's row before
        its badges: class, slot, skill icons (tcgnecro/icons.py). Default: none."""
        return []

    def icon(self, name: str | None, title: str | None = None, css: str = "") -> Markup:
        """One of the game's icons as HTML, or "" when it has none by that name."""
        from tcgnecro import icons
        return icons.icon(self.game_id, name, title, css)

    def art_key(self, card: DeckCard) -> str:
        """The value of [art] field for this card (attrs, then raw data)."""
        return art_key(card, self.config.art.field) if self.config.art else ""

    def art_box(self, card: DeckCard):
        """Where this card's illustration is ([x, y, w, h] fractions of the
        upright card, tcgnecro/art.py), or None for no art crop. Order: the
        card's own `art_box` (custom cards), [art.cards], the landscape box
        for its kind, the box for its kind, [art] default."""
        from tcgnecro import art
        cfg = self.config.art
        if cfg is None:
            return None
        value = art_key(card, cfg.field)
        for box in (card.raw.get("art_box"), cfg.cards.get(card.id),
                    cfg.landscape.get(value) if card.landscape else None,
                    cfg.boxes.get(value), cfg.default):
            if box is not None:
                return art.valid_box(box)
        return None

    def detail_fields(self, card: DeckCard) -> list[tuple[str, str]]:
        """(label, value) pairs for the card detail view."""
        return []

    def related_cards(self, card: DeckCard, pool: Pool) -> list[DeckCard]:
        """Cards that come with this one, shown beside it on hover and in its
        detail view (SWLCG: the five command cards of an objective set)."""
        return []

    def related_label(self) -> str:
        """Heading for the related cards in the detail view."""
        return "Comes with"

    # ----- import / export --------------------------------------------------

    def import_deck(self, source: str, pool: Pool) -> Deck:
        """Build a Deck from a URL or pasted text. The returned deck needs no
        id; the caller assigns one."""
        raise NotImplementedError(f"Importing decks isn't supported for {self.game_id} yet")

    # ----- sync with the source site (deckbuilder/sync.py) -------------------

    def sync_link(self, source: str) -> dict | None:
        """If `source` (an import URL) can be kept in sync, the link to store:
        at least {"provider", "provider_name", "kind", "remote_id"}. None
        means decks from this source can only be imported once."""
        return None

    def fetch_remote(self, link: dict, pool: Pool) -> RemoteDeck:
        """The newest version of a linked deck, following the site's upgrade
        chain. Raise ValueError with a readable message for decks that can't
        be read (private, deleted)."""
        raise NotImplementedError(f"Syncing decks isn't supported for {self.game_id}")

    def print_list(self, deck: Deck) -> list[tuple[str, int]]:
        """(card_id, copies) to print as proxies. Default: identity + slots."""
        out = [(deck.identity, 1)] if deck.identity else []
        return out + list(deck.slots.items())


def art_key(card: DeckCard, field: str) -> str:
    value = card.get(field)
    if value is None:
        value = card.raw.get(field)
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value or "")
