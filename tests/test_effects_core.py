"""The card effects engine's game-agnostic core (deckbuilder/effects): the
expression language, checking and compiling entries, and running effects.

The second half writes a few Marvel Champions player cards against a toy
vocabulary, to keep the core honest about not being Arkham-only: targets,
attachments, lasting effects, bound results, per-effect conditions, named
counters and game-defined costs and functions."""

import pytest

from tcgnecro.deckbuilder.effects import (
    WILD,
    Context,
    ExprError,
    LastingEffects,
    Vocabulary,
    compile_entry,
    compile_expr,
    run,
    summary,
    use,
)
from tcgnecro.deckbuilder.effects.loader import load_table

# ----- expressions -----------------------------------------------------------------


class T:
    kind, skill, margin, passed, traits = "investigate", "intellect", 2, True, {"Item", "Tool"}


def ev(text, **vars):
    return compile_expr(text)(Context(None, **vars))


def test_operators_and_precedence():
    assert ev("1 + 2 * 3") == 7
    assert ev("(1 + 2) * 3") == 9
    assert ev("7 / 2") == 3 and ev("7 % 2") == 1 and ev("1 / 0") == 0
    assert ev("-x + 1", x=3) == -2
    assert ev("a | b & c", a=True, b=False, c=False) is True     # & binds tighter
    assert ev("not a & b", a=False, b=True) is True
    assert ev("a and b or c", a=False, b=True, c=True) is True
    assert ev("test.margin >= 2 & test.kind == 'investigate'", test=T) is True
    assert ev("test.skill ?? ['intellect', 'agility']", test=T) is True
    assert ev("test.traits ?? ['Weapon']", test=T) is False       # a set on the left: any of its items
    assert ev("test.traits !?? ['Weapon']", test=T) is True
    assert ev("min(15, d) + max(1, 2) + count(xs)", d=20, xs=[1, 2]) == 19
    assert ev("pick(n > 2, 'big', 'small')", n=3) == "big"
    assert ev("missing.attr == null", missing=None) is True


def test_compile_checks_names_functions_and_attributes():
    with pytest.raises(ExprError, match="Unknown name 'hnad'"):
        compile_expr("hnad >= 3", names={"hand"})
    with pytest.raises(ExprError, match="Unknown function 'sqrt'"):
        compile_expr("sqrt(4)")
    with pytest.raises(ExprError, match="did you mean 'test.margin'"):
        compile_expr("test.mragin > 0", names={"test"}, attrs={"test": {"margin", "kind"}})
    with pytest.raises(ExprError, match="Use == or"):
        compile_expr("a = 1")
    with pytest.raises(ExprError, match="Unexpected end"):
        compile_expr("a >=")
    assert compile_expr("2 + 3").constant and compile_expr("2 + 3").value == 5
    assert compile_expr(4).value == 4


def test_wild_matches_whatever_is_unknown():
    cond = compile_expr("test.skill ?? ['intellect'] & test.kind ?? ['investigate'] & hand >= 3")
    ctx = Context(None, test=type("P", (), {"skill": "intellect", "kind": WILD}), hand=WILD)
    assert cond(ctx)
    ctx = Context(None, test=type("P", (), {"skill": "combat", "kind": WILD}), hand=WILD)
    assert not cond(ctx)


# ----- a toy vocabulary --------------------------------------------------------------


def number(value, c):
    return [], c.amount(value)


def flag(value, c):
    return [] if isinstance(value, bool) else ["should be true or false"]


def card_counters(value, c):
    ok = isinstance(value, dict) and all(isinstance(v, int) for v in value.values())
    return [] if ok else ["should be an object like {\"web\": 3}"]


def lasting(value, c):
    if not isinstance(value, dict) or "until" not in value:
        return ["should be {\"until\": [...], \"do\": [...]}"], value
    return [], {**value, "do": c.effects(value.get("do", []), ".do")}


def printed(ctx, cards, resource):
    """How many printed resources of a kind these cards have."""
    return sum(card.get("resources", {}).get(resource, 0) for card in cards or [])


MC = Vocabulary(
    game="toy_marvel",
    triggers={"action": set(), "constant": set(), "would_take_damage": {"trigger"}, "would_be_defeated": {"trigger"},
              "after_enter": {"trigger"}, "after_attack": {"trigger"}, "resource": set(), "paying": {"paying_for"}},
    names={"form", "damage_taken", "attached_to", "me"},
    functions={"printed": printed},
    costs={"exhaust": flag, "counters": card_counters, "resources": number, "play": flag},
    effects={"damage": number, "heal": number, "draw": number, "remove_threat": number, "generate": lambda v, c: [],
             "stat": lambda v, c: [], "discard_top": number, "discard_self": flag, "cost": number,
             "prevent": lambda v, c: [], "lasting": lasting},
    facts={"counters": card_counters, "attach": lambda v, c: [], "consequential": lambda v, c: []},
    fields={"tags": lambda v, c: [], "forced": flag},
    attrs={"trigger": {"card", "attacker", "from", "target"}, "paying_for": {"aspect"}},
)


@MC.handler("odd")
def odd(game, card, when, ctx):
    game.log.append(("odd", when))


class Toy:
    """Just enough game to watch effects happen."""

    def __init__(self, deck=()):
        self.log = []
        self.deck = list(deck)
        self.lasting = LastingEffects()

    def apply(self, effect, value, ctx):
        target = ctx.get("target") if "target" in ctx.vars else None
        if effect.name == "discard_top":
            top, self.deck = self.deck[:value], self.deck[value:]
            self.log.append(("discard_top", value))
            return top
        self.log.append((effect.name, value, target) if target is not None else (effect.name, value))

    def choose_target(self, spec, ctx):
        if isinstance(spec, str) and spec.startswith("trigger."):
            return getattr(ctx.get("trigger"), spec.split(".", 1)[1])
        return f"<{spec}>"


def compiled(code, raw):
    e, problems = compile_entry(MC, code, raw)
    assert problems == [], problems
    return e


# ----- the Marvel paper cards (design doc, 2026-12-07) ---------------------------------


def test_marvel_cards_compile_and_run():
    kick = compiled("01005", {"name": "Swinging Web Kick", "abilities": [
        {"when": "action", "if": "form == 'hero'", "tags": ["attack"], "target": "enemy", "do": [{"damage": 8}]}]})
    ab = kick.on("action")[0]
    assert ab.ok(Context(None, form="hero")) and not ab.ok(Context(None, form="alter_ego"))
    g = Toy()
    use(ab, Context(None, form="hero"), g)
    assert g.log == [("damage", 8, "<enemy>")]

    slam = compiled("01021", {"name": "Gamma Slam", "abilities": [
        {"when": "action", "do": [{"damage": "min(15, damage_taken)"}]}]})
    g = Toy()
    run(slam.abilities[0].do, Context(None, damage_taken=22), g)
    assert g.log == [("damage", 15)]


def test_bound_results_and_game_functions():
    blast = compiled("01031", {"name": "Repulsor Blast", "abilities": [
        {"when": "action", "do": [{"damage": 1}, {"discard_top": 5, "as": "milled"},
                                  {"damage": "2 * printed(milled, 'energy')"}]}]})
    deck = [{"resources": {"energy": 1}}, {"resources": {"physical": 1}}, {"resources": {"energy": 2}},
            {}, {"resources": {"wild": 1}}, {"resources": {"energy": 1}}]
    g = Toy(deck)
    run(blast.abilities[0].do, Context(None), g)
    assert g.log == [("damage", 1), ("discard_top", 5), ("damage", 6)]


def test_per_effect_conditions():
    hulk = compiled("01050", {"name": "Hulk", "consequential": {"attack": 1}, "abilities": [
        {"when": "after_attack", "forced": True, "do": [
            {"discard_top": 1, "as": "top"},
            {"if": "printed(top, 'physical') | printed(top, 'wild')", "target": "enemy", "damage": 2},
            {"if": "printed(top, 'energy') | printed(top, 'wild')", "target": "each_character", "damage": 1},
            {"if": "printed(top, 'mental') | printed(top, 'wild')", "discard_self": True}]}]})
    g = Toy([{"resources": {"wild": 1}}])
    run(hulk.abilities[0].do, Context(None), g)
    assert g.log == [("discard_top", 1), ("damage", 2, "<enemy>"), ("damage", 1, "<each_character>"),
                     ("discard_self", True, "<each_character>")]
    g = Toy([{"resources": {"mental": 1}}])
    run(hulk.abilities[0].do, Context(None), g)
    assert g.log == [("discard_top", 1), ("discard_self", True)]


def test_targets_from_the_trigger_and_attachments():
    hawkeye = compiled("01066", {"name": "Hawkeye", "counters": {"arrow": 4}, "abilities": [
        {"when": "after_enter", "if": "trigger.card == 'minion'", "cost": {"counters": {"arrow": 1}},
         "target": "trigger.card", "do": [{"damage": 2}]}]})
    assert hawkeye.fact("counters") == {"arrow": 4}
    assert hawkeye.abilities[0].cost == {"counters": {"arrow": 1}}
    trigger = type("Trig", (), {"card": "minion"})
    g = Toy()
    ctx = Context(None, trigger=trigger)
    assert hawkeye.abilities[0].ok(ctx)
    use(hawkeye.abilities[0], ctx, g)
    assert g.log == [("damage", 2, "minion")]

    tracer = compiled("01007", {"name": "Spider-Tracer", "attach": "minion", "abilities": [
        {"when": "would_be_defeated", "if": "trigger.card == attached_to", "forced": True, "target": "scheme",
         "do": [{"remove_threat": 3}]}]})
    ab = tracer.abilities[0]
    assert ab.ok(Context(None, trigger=trigger, attached_to="minion"))
    assert not ab.ok(Context(None, trigger=trigger, attached_to="villain"))


def test_lasting_effects_hold_until_their_event():
    heli = compiled("01092", {"name": "Helicarrier", "abilities": [
        {"when": "action", "cost": {"exhaust": True},
         "do": [{"lasting": {"until": ["phase_end", "card_played"], "do": [{"cost": -1}]}}]}]})
    g = Toy()
    run(heli.abilities[0].do, Context(None), g)
    assert g.log == [] and len(g.lasting.active()) == 1
    held = g.lasting.active()[0]
    assert held.until == {"phase_end", "card_played"} and held.effects[0].value == -1
    assert g.lasting.expire("round_end") == [] and g.lasting
    assert len(g.lasting.expire("card_played")) == 1 and not g.lasting


def test_costs_and_payment_context():
    shooter = compiled("01008", {"name": "Web-Shooter", "counters": {"web": 3}, "abilities": [
        {"when": "resource", "if": "form == 'hero'", "cost": {"exhaust": True, "counters": {"web": 1}},
         "do": [{"generate": "wild"}]}]})
    assert shooter.abilities[0].cost == {"exhaust": True, "counters": {"web": 1}}
    protection = compiled("01079", {"name": "The Power of Protection", "abilities": [
        {"when": "paying", "if": "paying_for.aspect == 'protection'", "do": [{"generate": "wild"}]}]})
    ab = protection.abilities[0]
    assert ab.ok(Context(None, paying_for={"aspect": "protection"}))
    assert not ab.ok(Context(None, paying_for={"aspect": "justice"}))


# ----- checking ------------------------------------------------------------------------


def test_compile_reports_every_problem_with_where_it_is():
    _, problems = compile_entry(MC, "x", {"name": "Bad", "colour": "red", "abilities": [
        {"when": "actoin"},
        {"when": "action", "if": "frm == 'hero'", "cost": {"exhaust": "yes", "mana": 1},
         "do": [{"damage": 1, "heal": 1}, {"dmg": 2}, {"damage": "2 *"}], "limit": "forever", "colour": 1}]})
    text = "\n".join(problems)
    assert "x (Bad) unknown key 'colour'" in text
    assert "ability 1: unknown trigger 'actoin' (did you mean 'action'?)" in text
    assert "ability 2.if: Unknown name 'frm'" in text
    assert "ability 2.cost.exhaust: should be true or false" in text
    assert "unknown cost 'mana'" in text
    assert "should have exactly one effect, has damage, heal" in text
    assert "unknown effect 'dmg'" in text
    assert "Unexpected end" in text
    assert "limit should be" in text
    assert "ability 2: unknown key 'colour'" in text
    _, problems = compile_entry(MC, "y", {"name": "Y", "handler": "nope"})
    assert problems == ["y (Y) unknown handler 'nope'"]


def test_handlers_and_summary():
    e = compiled("z", {"name": "Odd", "handler": "odd",
                       "abilities": [{"when": "action", "do": [{"draw": 2}, {"damage": 1}, {"draw": 1},
                                                               {"damage": "damage_taken"},
                                                               {"if": "form == 'hero'", "heal": 3}]}]})
    g = Toy()
    e.handler(g, None, "action", None)
    assert g.log == [("odd", "action")]
    assert summary(e.abilities[0].do) == {"draw": 3, "damage": 1}   # conditional and computed amounts left out
    assert not e.abilities[0].plain and compiled("p", {"abilities": [{"when": "action", "do": [{"draw": 1}]}]}) \
        .abilities[0].plain


def test_loader_lays_the_server_file_over_the_bundled_one(tmp_path):
    bundled = tmp_path / "bundled.json"
    bundled.write_text('{"_about": "x", "a": {"name": "A"}, "b": {"name": "B"}, "c": {"name": "C"}}')
    override = tmp_path / "server.json"
    override.write_text('{"a": null, "b": {"name": "B2", "colour": 1}, "d": {"name": "D", "old": true}}')

    def upgrade(raw):
        return {"name": raw["name"] + " (converted)"} if raw.get("old") else None

    entries, warnings = load_table(MC, bundled, override, upgrade)
    assert sorted(entries) == ["c", "d"]
    assert entries["d"].name == "D (converted)"
    assert any("unknown key 'colour'" in w for w in warnings)
    assert any("old format (d)" in w for w in warnings)
    override.write_text("[1, 2]")
    entries, warnings = load_table(MC, bundled, override)
    assert sorted(entries) == ["a", "b", "c"] and "not used" in warnings[0]
