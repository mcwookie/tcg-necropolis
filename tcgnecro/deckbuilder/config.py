"""The per-game deck builder config, read from games/<id>/deckbuilder.toml.

Everything here is data a non-programmer could reasonably edit: which filters
exist and their defaults, sort orders, how the deck list is grouped, colors,
and how [tokens] in card text are drawn. Game *rules* live in Python, in the
game's deckbuilder.py.

docs/DECKBUILDER.md has an annotated reference for every field.
"""

import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class FilterOption(BaseModel):
    value: str
    label: str
    color: str | None = None  # CSS color for a swatch next to the option


class FilterConfig(BaseModel):
    """One control in the filter panel.

    - multiselect: card passes if attrs[field] (a value or a list) contains any
      of the selected options. No selection means no filtering.
    - range: card passes if min <= attrs[field] <= max. Cards with no value
      pass only if `none_passes`.
    - text: card passes if every word typed appears in one of `fields`.
    - toggle: a checkbox the game's plugin interprets (plugin.toggle_filter).
    """

    key: str
    label: str
    type: Literal["multiselect", "range", "text", "toggle"]
    field: str | None = None
    fields: list[str] = Field(default_factory=list)
    options: list[FilterOption] = Field(default_factory=list)
    min: int | None = None
    max: int | None = None
    none_passes: bool = True
    default: Any = None
    help: str | None = None


class SortConfig(BaseModel):
    key: str
    label: str
    # attrs keys to sort by, in order. Prefix with "-" for descending.
    fields: list[str]


class GroupConfig(BaseModel):
    value: str
    label: str


class IconConfig(BaseModel):
    """How a [token] in card text is drawn: a short label in a styled badge."""

    label: str
    title: str | None = None  # tooltip; defaults to the token name
    css: str | None = None    # extra CSS class
    # An icon file (static/icons/<game>/<svg>.svg) to draw instead of the label;
    # defaults to the token's own name. Without the file, the label is used.
    svg: str | None = None


class BadgeConfig(BaseModel):
    """A small figure shown on each card row, e.g. the cost."""

    field: str
    title: str
    format: str = "{}"


class ChartConfig(BaseModel):
    """One chart in the Statistics section of the deck page (deckbuilder/stats.py).

    Counts the copies of the main deck's cards by the value of attrs[field].
    A list value counts each item (two willpower icons count twice); `split`
    breaks a string into several values ("Item. Weapon.").

    - bars: one bar per value, most copies first unless `order` says otherwise.
    - curve: a column per whole number (costs, levels), with the average.
      Values of `max` or more share the last column ("6+").
    """

    title: str
    field: str
    type: Literal["bars", "curve"] = "bars"
    split: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)  # value -> label; see stats.label_for
    order: list[str] = Field(default_factory=list)        # values shown first, in this order
    skip: list[str] = Field(default_factory=list)         # values left out
    colors: bool = False   # color each bar from the game's [colors]
    icons: bool = False    # draw the game's icon for each value beside its label
    limit: int = 0         # bars: show this many, fold the rest into "Other"
    max: int | None = None # curve: last column, shown as "max+"
    help: str | None = None


class DrawsConfig(BaseModel):
    """The deck page's Draw odds (deckbuilder/stats.py, draw_odds): the
    chance of having at least one card of each value of some charts in the
    opening hand, and by a later turn.

    Which cards are shuffled into the draw deck, which are drawn again if
    they come up in the opening hand, and the hand size are the plugin's
    (draw_deck, hand_size); `hand` is the size when the plugin doesn't say.
    """

    hand: int = 5
    per_turn: int = 0      # cards drawn each turn after the first; 0: count cards drawn, not turns
    default: int = 3       # turn shown at first (or, with per_turn 0, cards drawn after the hand)
    charts: list[str] = Field(default_factory=list)  # chart titles to use, in this order; empty: all
    help: str | None = None


class ArtConfig(BaseModel):
    """Where the illustration sits on each kind of card, for the small art
    crops beside card names (tcgnecro/art.py). Boxes are [x, y, width, height]
    as fractions of the upright card without bleed."""

    field: str = "kind"     # attrs key whose value picks the box
    boxes: dict[str, list[float]] = Field(default_factory=dict)
    default: list[float] | None = None   # for values not in `boxes`; none means no art for them
    cards: dict[str, list[float]] = Field(default_factory=dict)  # card id -> box, for odd ones out
    # A different box for landscape cards of a kind (investigators), keyed the same way.
    landscape: dict[str, list[float]] = Field(default_factory=dict)


class QueryConfig(BaseModel):
    """Field names for BuildQL queries (deckbuilder/buildql.py).

    Any key of a card's attrs or raw data already works by its own name; this
    adds friendlier names and aliases, and says how to read some values.
    """

    # query name -> where to read it: "key" (attrs, then raw), "attrs.key",
    # "raw.key", or a list of those whose values are combined.
    fields: dict[str, str | list[str]] = Field(default_factory=dict)
    # Help text for fields, shown under the query box (name -> description).
    # Fields listed here are the ones the help shows, in this order.
    help: dict[str, str] = Field(default_factory=dict)
    # data key -> separator, for strings that hold several values
    # ("Item. Weapon." -> ["Item", "Weapon"]).
    split: dict[str, str] = Field(default_factory=lambda: {"traits": "."})
    # data keys holding rules text: == on these is an exact substring match.
    text_fields: list[str] = Field(default_factory=lambda: ["text", "flavor", "back_text", "real_text"])

    def field_names(self) -> dict[str, list[str]]:
        """Each `help` entry's other names: the fields that read the same data."""
        out = {}
        for name in self.help:
            target = self.fields.get(name, name)
            out[name] = [k for k, v in self.fields.items() if v == target and k != name]
        return out


class GameConfig(BaseModel):
    identity_label: str = "Identity"   # "Investigator", "Hero", "Identity"...
    identity_required: bool = True
    default_copies: int = 3            # copy limit when a card doesn't say
    color_field: str | None = None     # attrs key whose value picks a row color
    colors: dict[str, str] = Field(default_factory=dict)
    subtitle_field: str | None = None  # attrs key shown under a card's name
    badges: list[BadgeConfig] = Field(default_factory=list)
    group_field: str = "kind"          # attrs key the deck list is grouped by
    groups: list[GroupConfig] = Field(default_factory=list)  # order + labels
    filters: list[FilterConfig] = Field(default_factory=list)
    sorts: list[SortConfig] = Field(default_factory=list)
    page_size: int = 0                 # card rows per "Show more"; 0 shows every card at once
    icons: dict[str, IconConfig] = Field(default_factory=dict)
    query: QueryConfig = Field(default_factory=QueryConfig)
    charts: list[ChartConfig] = Field(default_factory=list)  # the deck page's Statistics
    art: ArtConfig | None = None       # card art crops beside names; none means no art
    draws: DrawsConfig | None = None   # the deck page's Draw odds; none means no odds

    @classmethod
    def load(cls, path: Path) -> "GameConfig":
        return cls.model_validate(tomllib.loads(path.read_text()))

    def filter(self, key: str) -> FilterConfig | None:
        return next((f for f in self.filters if f.key == key), None)

    def group_label(self, value: str) -> str:
        return next((g.label for g in self.groups if g.value == value), value.title())

    def group_order(self, value: str) -> int:
        order = [g.value for g in self.groups]
        return order.index(value) if value in order else len(order)
