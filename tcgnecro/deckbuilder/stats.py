"""Deck statistics for the deck page: the charts listed under [[charts]] in a
game's deckbuilder.toml (config.ChartConfig).

Everything counts copies in the deck's main part (`deck.slots`): a card in
the deck twice counts twice. The template draws the results as plain HTML
bars, so there is no chart library to load.
"""

from dataclasses import dataclass, field
from math import comb

from markupsafe import Markup

from tcgnecro import icons
from tcgnecro.deckbuilder.config import ChartConfig
from tcgnecro.deckbuilder.model import Deck, Pool


@dataclass
class Bar:
    value: str          # the attrs value ("asset", "willpower", "3")
    label: str          # what to show ("Assets", "Willpower", "3")
    count: int
    share: float        # count / the chart's largest count, for the bar length
    color: str | None = None
    icon: Markup | str = ""


@dataclass
class Chart:
    title: str
    type: str                       # "bars" or "curve"
    bars: list[Bar]
    total: int                      # copies counted (a card with two icons counts once)
    average: float | None = None    # curve only
    missing: int = 0                # curve: copies with no value (no cost, X cost)
    help: str | None = None
    note: str | None = None


def _values(raw, split: str | None) -> list[str]:
    """attrs value -> the values it counts as."""
    if raw is None or raw == "" or raw is False:
        return []
    if isinstance(raw, (list, tuple, set)):
        return [str(v) for v in raw if v is not None and v != ""]
    if split and isinstance(raw, str):
        return [v.strip() for v in raw.split(split) if v.strip()]
    return [str(raw)]


def label_for(plugin, chart: ChartConfig, value: str) -> str:
    """The chart's own labels, else the deck list's group label (for the
    field the list is grouped by), else a filter option's label for the same
    field, else the value as written (title-cased if it's all lower case)."""
    config = plugin.config
    if value in chart.labels:
        return chart.labels[value]
    if chart.field == config.group_field and any(g.value == value for g in config.groups):
        return config.group_label(value)
    for f in config.filters:
        if f.field == chart.field or f.key == chart.field:
            for option in f.options:
                if option.value == value:
                    return option.label
    return value.title() if value.islower() else value


def _bars_chart(plugin, chart: ChartConfig, cards) -> Chart:
    counts: dict[str, int] = {}
    total = 0
    for card, qty in cards:
        values = [v for v in _values(card.get(chart.field), chart.split) if v not in chart.skip]
        if values:
            total += qty
        for v in values:
            counts[v] = counts.get(v, 0) + qty
    order = {v: i for i, v in enumerate(chart.order)}
    items = sorted(counts.items(), key=lambda kv: (order.get(kv[0], len(order)), -kv[1], kv[0].lower()))
    note = None
    if chart.limit and len(items) > chart.limit:
        rest = items[chart.limit:]
        items = items[:chart.limit]
        note = f"{len(rest)} more, with {sum(c for _, c in rest)} in all"
    top = max((c for _, c in items), default=0) or 1
    bars = []
    for value, count in items:
        label = label_for(plugin, chart, value)
        icon = plugin.icon(icons.slug(value), label) if chart.icons else ""
        color = plugin.config.colors.get(value) if chart.colors else None
        bars.append(Bar(value, label, count, count / top, color, icon))
    return Chart(chart.title, "bars", bars, total, help=chart.help, note=note)


def _number(raw) -> int | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return int(raw) if raw >= 0 else None   # ArkhamDB writes X costs as -2
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    return None


def _curve_chart(plugin, chart: ChartConfig, cards) -> Chart:
    counts: dict[int, int] = {}
    total = missing = weighted = 0
    for card, qty in cards:
        n = _number(card.get(chart.field))
        if n is None:
            missing += qty
            continue
        total += qty
        weighted += n * qty
        key = min(n, chart.max) if chart.max is not None else n
        counts[key] = counts.get(key, 0) + qty
    bars = []
    if counts:
        last = chart.max if chart.max is not None else max(counts)
        last = max(last, max(counts))
        top = max(counts.values())
        for n in range(0, last + 1):
            count = counts.get(n, 0)
            label = f"{n}+" if chart.max is not None and n == chart.max else str(n)
            bars.append(Bar(str(n), label, count, count / top))
    average = weighted / total if total else None
    return Chart(chart.title, "curve", bars, total, average, missing, help=chart.help)


def deck_charts(plugin, deck: Deck, pool: Pool) -> list[Chart]:
    """The game's charts for this deck, leaving out ones with nothing to show."""
    cards = [(card, qty) for cid, qty in deck.slots.items() if qty > 0 and (card := pool.get(cid))]
    out = []
    for chart in plugin.config.charts:
        result = _curve_chart(plugin, chart, cards) if chart.type == "curve" else _bars_chart(plugin, chart, cards)
        if result.bars:
            out.append(result)
    return out


# ----- draw odds ------------------------------------------------------------------
#
# The chance of having at least one card of a kind: in the opening hand, and
# by a later turn (hypergeometric, counting copies). Cards that are redrawn
# in the opening hand (Arkham weaknesses) can't be in it, so the hand is
# drawn from the other cards; they're shuffled back in afterwards, so later
# draws come from everything left. The deck page recomputes the later column
# in the browser when the turn changes (the same formula, in _deck_odds.html).

@dataclass
class OddsRow:
    value: str
    label: str
    kept: int           # matching copies that stay in an opening hand
    redrawn: int        # matching copies that are redrawn from it
    opening: float
    later: float
    icon: Markup | str = ""

    @property
    def copies(self) -> int:
        return self.kept + self.redrawn


@dataclass
class OddsGroup:
    title: str
    rows: list[OddsRow]
    missing: int = 0    # curve: copies with no value


@dataclass
class Odds:
    hand: int
    kept: int           # copies that can be in the opening hand
    redrawn: int        # copies redrawn from it
    per_turn: int
    step: int           # the turn (or cards drawn after the hand) shown
    groups: list[OddsGroup] = field(default_factory=list)
    help: str | None = None

    @property
    def cards(self) -> int:
        return self.kept + self.redrawn

    def drawn_after_hand(self, step: int) -> int:
        """Cards drawn after the opening hand by this turn (or step)."""
        return self.per_turn * max(step - 1, 0) if self.per_turn else max(step, 0)

    def seen(self, step: int) -> int:
        return min(self.hand, self.kept) + self.drawn_after_hand(step)

    @property
    def last_step(self) -> int:
        """The step by which the whole deck has been drawn."""
        rest = self.cards - min(self.hand, self.kept)
        if self.per_turn:
            return 1 + -(-rest // self.per_turn)
        return rest


def _ratio(n: int, k: int, total: int) -> float:
    """C(n, k) / C(total, k): the chance that k cards drawn from `total`
    all come from a particular `n` of them."""
    if k <= 0:
        return 1.0
    if n < k:
        return 0.0
    return comb(n, k) / comb(total, k)


def chance(kept: int, redrawn: int, deck_kept: int, deck_redrawn: int, hand: int, later: int = 0) -> float:
    """At least one of the matching copies (kept + redrawn of them) in an
    opening hand of `hand` cards drawn from the deck_kept cards that stay,
    or among the next `later` cards drawn from what's left."""
    hand = min(hand, deck_kept)
    rest = deck_kept + deck_redrawn - hand
    later = min(max(later, 0), rest)
    none = _ratio(deck_kept - kept, hand, deck_kept) if deck_kept else 1.0
    if none and later:
        none *= _ratio(rest - kept - redrawn, later, rest)
    return 1.0 - none


def _odds_values(chart: ChartConfig, card) -> list[str]:
    """The values a card counts for in a chart's odds: each once."""
    if chart.type == "curve":
        n = _number(card.get(chart.field))
        if n is None:
            return []
        return [str(min(n, chart.max) if chart.max is not None else n)]
    out = []
    for v in _values(card.get(chart.field), chart.split):
        if v not in chart.skip and v not in out:
            out.append(v)
    return out


def _odds_group(plugin, chart: ChartConfig, cards, odds: Odds) -> OddsGroup:
    kept: dict[str, int] = {}
    redrawn: dict[str, int] = {}
    missing = 0
    for card, qty, redraw in cards:
        values = _odds_values(chart, card)
        if not values:
            missing += qty
        for v in values:
            into = redrawn if redraw else kept
            into[v] = into.get(v, 0) + qty
    keys = set(kept) | set(redrawn)
    if chart.type == "curve":
        items = sorted(keys, key=int)
    else:
        order = {v: i for i, v in enumerate(chart.order)}
        total = lambda v: kept.get(v, 0) + redrawn.get(v, 0)
        items = sorted(keys, key=lambda v: (order.get(v, len(order)), -total(v), v.lower()))
    later = odds.drawn_after_hand(odds.step)
    rows = []
    for value in items:
        k, r = kept.get(value, 0), redrawn.get(value, 0)
        if chart.type == "curve":
            label = f"{value}+" if chart.max is not None and int(value) == chart.max else value
            icon = ""
        else:
            label = label_for(plugin, chart, value)
            icon = plugin.icon(icons.slug(value), label) if chart.icons else ""
        rows.append(OddsRow(
            value, label, k, r,
            chance(k, r, odds.kept, odds.redrawn, odds.hand),
            chance(k, r, odds.kept, odds.redrawn, odds.hand, later), icon))
    return OddsGroup(chart.title, rows, missing if chart.type == "curve" else 0)


def draw_odds(plugin, deck: Deck, pool: Pool, step: int | None = None) -> Odds | None:
    """The deck page's Draw odds, or None when the game has none ([draws] in
    its deckbuilder.toml) or the deck has no cards to draw."""
    config = plugin.config.draws
    if config is None:
        return None
    cards = [(c, q, r) for c, q, r in plugin.draw_deck(deck, pool) if q > 0]
    if not cards:
        return None
    odds = Odds(
        hand=plugin.hand_size(deck, pool),
        kept=sum(q for _, q, r in cards if not r),
        redrawn=sum(q for _, q, r in cards if r),
        per_turn=config.per_turn, step=0, help=config.help)
    odds.step = max(1 if odds.per_turn else 0, min(step if step is not None else config.default, odds.last_step))
    charts = {c.title: c for c in plugin.config.charts}
    chosen = [charts[t] for t in config.charts if t in charts] if config.charts else plugin.config.charts
    for chart in chosen:
        group = _odds_group(plugin, chart, cards, odds)
        if group.rows:
            odds.groups.append(group)
    return odds
