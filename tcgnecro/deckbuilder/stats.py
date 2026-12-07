"""Deck statistics for the deck page: the charts listed under [[charts]] in a
game's deckbuilder.toml (config.ChartConfig).

Everything counts copies in the deck's main part (`deck.slots`): a card in
the deck twice counts twice. The template draws the results as plain HTML
bars, so there is no chart library to load.
"""

from dataclasses import dataclass, field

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
