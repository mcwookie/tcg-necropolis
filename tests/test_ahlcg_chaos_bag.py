"""Arkham simulator: a chaos bag that changes during the game (bless and curse
tokens, sealing, and cards that change the revealed token)."""

import pytest

from tcgnecro.games.ahlcg import simulate as sim
from tests.test_ahlcg_simulate import engine, sc

ZERO, MINUS1, SKULL, FAIL = ("0", 0, False), ("-1", -1, False), ("skull", -2, False), ("auto_fail", 0, True)


def asset(name, effect, **kw):
    return sc(name, effect=effect, **kw)


def enter(run, card):
    run._enter(card)
    return run.play[-1]


def test_checks():
    assert sim.check_effects({
        "1": {"name": "Shield", "seal": {"tokens": ["bless"], "max": 5, "discard_empty": True}},
        "2": {"name": "Keep", "abilities": [{"when": "play", "do": [{"bless": 4}]}]},
        "3": {"name": "Dice", "abilities": [{"when": "would_fail", "if": "test.token != 'auto_fail'",
                                             "cost": {"resources": 2}, "do": [{"redraw": True}]}]},
        "4": {"name": "Faith", "abilities": [{"when": "after_test", "if": "revealed(['curse', 'auto_fail']) > 0",
                                              "do": [{"bless": "revealed(['curse'])"}]}]},
    }) == []
    problems = sim.check_effects({
        "5": {"name": "A", "seal": {"tokens": ["banana"]}},
        "6": {"name": "B", "keep_cost": {"when": "lunch", "resources": 1}},
        "7": {"name": "C", "abilities": [{"when": "play", "do": [{"bless": "bag.blss"}]}]},
    })
    assert any("unknown token 'banana'" in p for p in problems)
    assert any("keep_cost" in p for p in problems)
    assert any("did you mean 'bag.bless'" in p for p in problems)


def test_bless_and_curse_reveal_another_token():
    # [0, -1] plus a bless: the 0 passes, the -1 fails, and the bless (+2) then
    # reveals the 0 or the -1, both passing at +2.
    table = sim._bag_table(((0, False), (-1, False)), 1, 0, 5)
    assert table[5] == pytest.approx(2 / 3)
    assert sim._bag_table(((0, False), (-1, False)), 0, 1, 5)[5] == pytest.approx(1 / 3)   # curse: never at 0
    run = engine(bag=(ZERO, MINUS1))
    assert run.chance(0) == 0.5
    assert run.add_tokens("bless", 1) == 1 and run.chance(0) == pytest.approx(2 / 3)
    assert run.add_tokens("bless", 20) == 9 and run.bless == 10   # 10 at most
    run.remove_tokens("bless", 10)
    assert run.chance(0) == 0.5 and run._plain


def test_revealed_bless_tokens_leave_the_bag_unless_returned():
    run = engine(goal=None, bag=())
    run.add_tokens("bless", 1)
    assert run.test("intellect", "investigate", 3, 5) == (True, 0)   # the bless: +2
    assert run.bless == 0
    run.add_tokens("bless", 1)
    method = run._method(sc("Blade", effect={"abilities": [{"when": "action", "test": {
        "action": "investigate", "return_tokens": ["bless"]}}]}).action_abilities[0], "investigate")
    run.test("intellect", "investigate", 3, 5, method)
    assert run.bless == 1


def test_sealing_takes_the_worst_token_and_leaving_play_releases_it():
    run = engine(bag=(ZERO, MINUS1, SKULL, FAIL))
    ward = enter(run, asset("Protective Incantation", {"seal": {"tokens": "any", "except": ["auto_fail"]},
                                                       "keep_cost": {"when": "turn_end", "resources": 1}}))
    assert ward.sealed == [SKULL] and SKULL not in run.bag and not run._plain
    assert run.chance(0) == pytest.approx(1 / 3)
    run.resources = 0
    run._keep_costs("turn_end")                     # can't pay: discarded, the skull goes back
    assert ward not in run.play and SKULL in run.bag and run._plain


def test_shield_of_faith_seals_blesses_and_cancels_attacks():
    run = engine(bag=(ZERO,), enemy_attacks="always")
    shield = sc("Shield of Faith", effect={"seal": {"tokens": ["bless"], "max": 5, "discard_empty": True},
                                           "abilities": [{"when": "enemy_attack", "if": "sealed > 0",
                                                          "cost": {"exhaust": True},
                                                          "do": [{"release": 1}, {"cancel_attack": True}]}]})
    assert not run._can_seal(shield)                # no bless in the bag yet: wait
    run.add_tokens("bless", 1)
    assert run._can_seal(shield)
    ip = enter(run, shield)
    assert len(ip.sealed) == 1 and run.bless == 0
    run.enemy_attack()
    assert run.damage == 0 and run.bless == 1 and ip not in run.play   # released, then discarded empty


def test_cards_fix_a_failing_token():
    counterspell = sc("Counterspell", "event", {"abilities": [{"when": "would_fail", "cost": {"play": True},
                                                               "if": "test.token ?? ['skull']",
                                                               "do": [{"cancel_token": True}]}]})
    run = engine(goal=0.5, bag=(SKULL,))
    run.hand = [counterspell]
    assert run.test("intellect", "investigate", 3, 3) == (True, 0) and counterspell in run.discard
    gamble = sc("Sure Gamble", "event", {"abilities": [{"when": "would_fail", "cost": {"play": True},
                                                       "do": [{"flip_token": True}]}]})
    run = engine(goal=0.5, bag=(SKULL,))
    run.hand = [gamble]
    assert run.test("intellect", "investigate", 3, 5) == (True, 0)   # -2 becomes +2
    dice = asset("Lucky Dice", {"abilities": [{"when": "would_fail", "if": "test.token != 'auto_fail'",
                                               "cost": {"resources": 2}, "do": [{"redraw": True}]}]})
    run = engine(goal=0.5, bag=(MINUS1,))
    run.play = [sim.InPlay(dice)]
    run.resources = 2
    assert not run.test("intellect", "investigate", 3, 3)[0] and run.resources == 0   # redrew the -1


def test_grotesque_statue_reveals_two_and_keeps_the_better():
    statue = sim.InPlay(asset("Grotesque Statue", {"counters": {"uses": 4}, "abilities": [
        {"when": "before_reveal", "cost": {"use": 1}, "do": [{"best_of": 2}]}]}))
    run = engine(goal=1.0, bag=(("1", 1, False), ZERO, FAIL))
    run.play = [statue]
    for _ in range(3):
        run.test("intellect", "investigate", 3, 4)   # only the +1 passes: worth a second look
    assert statue.uses == 1
    run.test("intellect", "investigate", 5, 4)       # sure enough already: no charge spent
    assert statue.uses == 1


def test_policy_blesses_when_it_helps_and_curses_only_for_enough():
    run = engine(goal=None, bag=(ZERO, MINUS1, ("-2", -2, False)))
    run.s.difficulty = 4
    faith = sc("Keep Faith", "event", {"abilities": [{"when": "play", "do": [{"bless": 4}]}]}, cost=2, fast=True)
    run.resources = 5
    assert run._useful_event(faith)
    run.add_tokens("bless", 10)
    assert not run._useful_event(faith)             # the bag is full of blesses already
    knowledge = sc("Deep Knowledge", "event", {"abilities": [{"when": "play", "do": [{"curse": 2}, {"draw": 3}]}]})
    run = engine(goal=None, bag=(ZERO, MINUS1))
    run.hand = [knowledge]
    assert run._useful_event(knowledge)
    run.hand = [knowledge] + [sc("Filler", "skill")] * 6
    assert not run._useful_event(knowledge)         # a full hand: not worth 2 curses
