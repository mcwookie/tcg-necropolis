"""The deck page's Draw odds (deckbuilder/stats.py draw_odds)."""

import itertools
from fractions import Fraction
from math import comb

import pytest

from tcgnecro.deckbuilder import registry, stats
from tcgnecro.templating import pct

from tests.test_accounts import app, data  # noqa: F401  (fixtures)
from tests.test_deck_page import make_pool
from tests.test_deckbuilder import AH, CARDS, card, client, deck  # noqa: F401  (client is a fixture)


def odds_for(d, p=None, step=None):
    p = p or make_pool()
    return stats.draw_odds(AH, d, AH.deck_pool(d, p), step)


def rows(odds, title):
    group = next(g for g in odds.groups if g.title == title)
    return {r.label: r for r in group.rows}


# ----- the formula ---------------------------------------------------------------

def test_plain_hypergeometric():
    # 3 copies in 30 cards: at least one in 5 cards, then by 8 cards seen.
    assert stats.chance(3, 0, 30, 0, 5) == pytest.approx(1 - comb(27, 5) / comb(30, 5))
    assert stats.chance(3, 0, 30, 0, 5, 3) == pytest.approx(1 - comb(27, 8) / comb(30, 8))
    assert stats.chance(0, 0, 30, 0, 5, 10) == 0
    assert stats.chance(3, 0, 30, 0, 5, 25) == 1                         # whole deck drawn
    assert stats.chance(1, 0, 3, 0, 5) == 1                              # hand bigger than the deck


def exact(kept_cards, redrawn_cards, hand, later, match):
    """Every order of the deck: draw `hand` cards, setting redrawn ones aside
    and drawing again, shuffle those back, then draw `later` more (every
    order of what's left). The chance of seeing a card in `match`."""
    deck = [(f"k{i}", False) for i in range(kept_cards)] + [(f"r{i}", True) for i in range(redrawn_cards)]
    hits = total = Fraction(0)
    for order in itertools.permutations(deck):
        drawn, rest = [], list(order)
        while len([c for c in drawn if not c[1]]) < hand and rest:
            drawn.append(rest.pop(0))
        in_hand = [c for c in drawn if not c[1]]
        back = rest + [c for c in drawn if c[1]]
        seen_hand = any(c[0] in match for c in in_hand)
        for after in itertools.permutations(back, min(later, len(back))):
            total += 1
            hits += seen_hand or any(c[0] in match for c in after)
    return hits / total


@pytest.mark.parametrize("match,later", [({"k0"}, 0), ({"k0"}, 1), ({"r0"}, 1), ({"r0"}, 2),
                                          ({"k0", "r0"}, 1), ({"k0", "k1", "r1"}, 2)])
def test_redrawn_cards_match_an_exact_count(match, later):
    kept = sum(1 for m in match if m[0] == "k")
    redrawn = sum(1 for m in match if m[0] == "r")
    want = exact(4, 2, 2, later, match)
    assert stats.chance(kept, redrawn, 4, 2, 2, later) == pytest.approx(float(want))


def test_pct_never_rounds_possible_to_impossible():
    assert [pct(p) for p in (0, 0.001, 0.25, 0.996, 1)] == ["0%", "<1%", "25%", ">99%", "100%"]


# ----- Arkham ----------------------------------------------------------------------

def test_arkham_weaknesses_redrawn_and_permanents_left_out():
    d = deck(_01016=2, _01030=2, _01040=2, _01050=1, _01043=1)            # 6 cards + a weakness + a permanent
    odds = odds_for(d)
    assert (odds.kept, odds.redrawn, odds.hand, odds.per_turn) == (6, 1, 5, 1)
    types = rows(odds, "Card types")
    assert "Weaknesses" in types and types["Weaknesses"].opening == 0      # never kept in the opening hand
    assert types["Weaknesses"].later > 0
    assert types["Assets"].copies == 2                                     # Charm (permanent) isn't drawn
    assert types["Assets"].opening == pytest.approx(1 - comb(4, 5) / comb(6, 5))


def test_arkham_charts_and_values():
    cards = [*CARDS, card("09001", "Pricey", cost=8), card("09002", "Two icons", type_code="skill",
                                                            skill_intellect=2)]
    d = deck(_01016=2, _09001=1, _09002=1, _01030=1, _01040=1)
    odds = odds_for(d, make_pool(cards))
    assert [g.title for g in odds.groups] == ["Card types", "Cost", "Skill icons", "Slots", "Traits"]
    cost = rows(odds, "Cost")
    assert list(cost) == ["3", "6+"] and cost["6+"].copies == 1
    assert next(g for g in odds.groups if g.title == "Cost").missing == 3  # skills, Emergency Cache: no cost
    assert rows(odds, "Skill icons")["Intellect"].copies == 2              # two icons, one card
    assert rows(odds, "Traits")["Weapon"].copies == 2


def test_arkham_turns():
    d = deck(_01016=2, _01030=2, _01040=2, _01020=4)                      # 10 cards
    odds = odds_for(d, step=3)
    assert odds.step == 3 and odds.seen(3) == 7                           # 5 + upkeep draws after turns 1 and 2
    assert rows(odds, "Card types")["Skills"].later == pytest.approx(1 - comb(8, 7) / comb(10, 7))
    assert odds.last_step == 6                                            # 5 more upkeeps empty it
    assert odds_for(d, step=99).step == 6


def test_no_odds_without_cards_or_config():
    assert odds_for(deck()) is None
    swlcg = registry.plugin("swlcg")
    assert swlcg.config.draws is None


def test_configured_charts_exist():
    for game in ("ahlcg", "marvel_champions", "swlcg", "meccg", "city_of_heroes"):
        config = registry.plugin(game).config
        if config.draws:
            titles = {c.title for c in config.charts}
            assert set(config.draws.charts) <= titles, game


# ----- the page ------------------------------------------------------------------

def test_deck_page_shows_draw_odds(client):
    r = client.post("/decks", data={"game": "ahlcg", "identity": "01001"}, follow_redirects=False)
    deck_id = r.headers["location"].split("/")[2]
    for code in ("01016", "01030", "01040"):
        client.post(f"/decks/{deck_id}/slots/{code}?delta=2")
    page = client.get(f"/decks/{deck_id}").text
    assert "Draw odds" in page and "Opening hand" in page and 'id="odds-step"' in page
    import re; print(re.search(r"Draw odds.*?</thead>", page, re.S).group(0)); assert "Turn 3" in page
