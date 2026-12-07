"""Arkham simulator: lasting effects ("until the end of the round") and what
happened this turn / this round."""

from tcgnecro.games.ahlcg import simulate as sim
from tests.test_ahlcg_simulate import engine, sc

INV = "test.kind == 'investigate'"


def lasting(until, *do):
    return {"lasting": {"until": until, "do": list(do)}}


def play(run, card):
    """Play an event for its effect, the way the policy would."""
    run.hand.append(card)
    run.resources += card.cost
    run._play_event(card, card.event_ability, run.ctx())


def event(name, *do, cond=None, cost=0, fast=True):
    ab = {"when": "play", "do": list(do)}
    if cond:
        ab["if"] = cond
    return sc(name, "event", {"abilities": [ab]}, cost=cost, fast=fast)


def test_lasting_effects_are_checked():
    ok = {"1": {"name": "On the Beat", "abilities": [{"when": "play", "if": "turn.actions <= 1",
                                                      "do": [lasting("turn_end", {"boost": 3, "if": INV})]}]},
          "2": {"name": "Hardboiled", "icons": {"add": {"combat": "round.attacks_passed"}}},
          "3": {"name": "Momentum", "abilities": [{"when": "committed", "if": "test.passed", "do": [
              lasting(["next_test", "phase_end"], {"boost": "min(test.margin, 3)"})]}]}}
    assert sim.check_effects(ok) == []
    problems = sim.check_effects({
        "4": {"name": "A", "abilities": [{"when": "play", "do": [lasting("forever", {"boost": 1})]}]},
        "5": {"name": "B", "abilities": [{"when": "play", "do": [lasting("turn_end", {"draw": 1})]}]},
        "6": {"name": "C", "icons": {"add": {"wild": "turn.acions"}}},
        "7": {"name": "D", "abilities": [{"when": "play", "do": [{"lasting": {"do": []}}]}]},
    })
    assert any("until: 'forever'" in p for p in problems)
    assert any("'draw' can't be lasting" in p for p in problems)
    assert any("did you mean 'turn.actions'" in p for p in problems)
    assert any("should be {\"until\"" in p for p in problems)


def test_lasting_boosts_apply_where_their_if_holds_and_expire():
    run = engine()
    run.in_turn = True
    play(run, event("On the Beat", lasting("turn_end", {"boost": 3, "if": INV})))
    play(run, event("Stygian Eye", lasting("round_end", {"boost": 1})))
    assert run.skill_value("intellect", "investigate") == 3 + 3 + 1
    assert run.skill_value("combat", "fight") == 3 + 1
    run.lasting.expire("turn_end")
    assert run.skill_value("intellect", "investigate") == 3 + 1
    run.lasting.expire("round_end")
    assert run.skill_value("intellect", "investigate") == 3


def test_lasting_amounts_are_fixed_when_they_start():
    run = engine()
    run.horror = 2
    play(run, event("Fight or Flight", lasting("round_end", {"skill": {"combat": "horror", "agility": "horror"}})))
    run.horror = 4
    assert run.skill_value("combat", "fight") == 3 + 2 and run.skill_value("intellect", "investigate") == 3


def test_use_skill_and_base_to():
    run = engine()
    run.s.inv.skills["intellect"] = 5
    play(run, event("Mind over Matter", lasting("round_end", {"use_skill": {"intellect": ["combat", "agility"]}})))
    assert run.skill_value("combat", "fight") == 5 and run.skill_value("willpower", None) == 3
    run.lasting.expire("round_end")
    play(run, event("Trial by Fire", lasting("turn_end", {"base_to": 7, "if": "test.skill == main_skill"})))
    assert run.skill_value("intellect", "investigate") == 7 and run.skill_value("combat", "fight") == 3


def test_no_tokens_and_next_test_effects_last_one_test():
    run = engine(goal=None, bag=(("auto_fail", 0, True),))
    assert run.chance(0) == 0.0
    play(run, event("Will to Survive", lasting(["next_test", "turn_end"], {"no_tokens": True})))
    assert run.chance(0) == 1.0 and run.chance(-1) == 0.0
    assert run.test("intellect", "investigate", 3, 3)[0]         # no token, so no auto-fail
    assert not run.lasting and not run.test("intellect", "investigate", 3, 3)[0]


def test_momentum_boosts_the_next_test_only():
    run = engine(goal=None, bag=(("0", 0, False),))
    momentum = sc("Momentum", "skill", {"abilities": [{"when": "committed", "if": "test.passed", "do": [
        lasting(["next_test", "phase_end"], {"boost": "min(test.margin, 3)"})]}]})
    run.tests_started = 1                                   # committed to the first test, which passed by 5
    ab = momentum.committed[0]
    run.do(ab.do, run.ctx(test=sim.TestInfo(kind="investigate", passed=True, margin=5)))
    run.lasting.after_test(1)                               # that test ends: still held
    assert run.skill_value("intellect", "investigate") == 3 + 3
    run.test("intellect", "investigate", 6, 3)              # the next test uses it up
    assert not run.lasting and run.skill_value("intellect", "investigate") == 3


def test_pumps_can_start_lasting_effects():
    run = engine(goal=1.0, bag=(("0", 0, False),))
    keen = sim.InPlay(sc("Keen Eye", effect={"abilities": [
        {"when": "during_test", "if": "test.skill == 'intellect'", "cost": {"resources": 2},
         "do": [{"boost": 1}, lasting("phase_end", {"skill": {"intellect": 1}})]}]}))
    run.play = [keen]
    run.resources = 4
    assert run.test("intellect", "investigate", 3, 4)[0] and run.resources == 2
    assert run.skill_value("intellect", "investigate") == 4           # the +1 lasts the phase
    run.lasting.expire("phase_end")
    assert run.skill_value("intellect", "investigate") == 3


def test_policy_plays_boosts_that_pay_for_themselves():
    hard = engine(goal=None, bag=(("0", 0, False), ("-1", -1, False)))
    hard.s.difficulty = 6
    beat = event("On the Beat", lasting("turn_end", {"boost": 3, "if": INV}), cond="turn.actions <= 1", cost=2)
    hard.hand, hard.resources, hard.in_turn = [beat], 2, True
    hard.turn_h["actions"] = 1
    assert not hard._boost(3) and beat in hard.discard and hard.skill_value("intellect", "investigate") == 6
    easy = engine(goal=None, bag=(("0", 0, False),))
    easy.s.difficulty = 1                                              # passes anyway: keep the card
    easy.hand, easy.resources, easy.in_turn = [beat], 2, True
    easy._boost(3)
    assert beat in easy.hand


def test_policy_spends_an_action_on_encyclopedia_when_it_helps():
    run = engine(goal=None, bag=(("0", 0, False), ("-1", -1, False), ("-2", -2, False)))
    run.s.difficulty = 5
    book = sim.InPlay(sc("Encyclopedia", effect={"abilities": [
        {"when": "action", "use_for": "boost", "cost": {"exhaust": True},
         "do": [lasting("phase_end", {"boost": 2, "if": "test.skill == main_skill"})]}]}))
    run.play, run.in_turn = [book], True
    assert run._boost(3) and book.exhausted and run.skill_value("intellect", "investigate") == 5
    assert not run._boost(3)                                           # exhausted


def test_turn_and_round_history():
    run = engine(goal=None, bag=(("0", 0, False),), action="fight")
    hardboiled = sc("Hardboiled", "skill", {"icons": {"add": {"combat": "round.attacks_passed",
                                                              "wild": "round.attacks_passed"}}},
                    icons={"combat": 1})
    assert run.icons(hardboiled, "combat", "fight") == 1
    run.test("combat", "fight", 5, 3)
    run.test("combat", "fight", 5, 3)
    assert run.round_h["attacks_passed"] == 2 and run.icons(hardboiled, "combat", "fight") == 1 + 4
    initiative = sc("Take the Initiative", "skill", {"icons": {"add": {"wild": "1 - turn.actions"}}},
                    icons={s: 3 for s in sim.SKILLS})
    run.turn_h["actions"] = 1
    assert run.icons(initiative, "combat", "fight") == 3
    run.turn_h["actions"] = 3
    assert run.icons(initiative, "combat", "fight") == 1


def test_pay_day_is_played_as_the_last_action_and_counts_actions():
    run = engine(goal=None)
    pay = event("Pay Day", {"resources": "turn.actions"}, {"end_turn": True}, fast=False)
    run.hand = [pay, sc("Filler", "skill"), sc("Filler", "skill")]
    run.resources = 0
    run.round_(1)
    # (upkeep reshuffles the discard pile to draw, so Pay Day may be back in hand)
    assert run.stats.actions == {"test": 2, "play": 1} and run.resources == 3 + 1


def test_first_action_events_and_round_conditions():
    run = engine(goal=None)
    wind = event("Second Wind", {"heal": {"damage": 1}}, {"heal": {"damage": 1}, "if": "round.treacheries > 0"},
                 cond="turn.actions == 1", fast=False)
    run.damage = 4
    run.in_turn, run.actions_left = True, 3
    run.hand = [wind]
    run.turn_h["actions"] = 2
    assert not run._useful_event(wind)
    run.turn_h["actions"] = 1
    run.round_h["treacheries"] = 1
    assert run._useful_event(wind)
    run._play_event(wind)
    assert run.damage == 2
