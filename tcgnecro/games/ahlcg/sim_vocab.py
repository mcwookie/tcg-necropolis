"""Arkham's words for the card effects engine (deckbuilder/effects).

The simulator (simulate.py) fires these triggers and applies these effects;
docs/SIMULATOR.md lists them for people writing entries. Checkers return a
list of problems; the core adds where they are.
"""

from __future__ import annotations

import re

from tcgnecro.deckbuilder.effects import Vocabulary

SKILLS = ("willpower", "intellect", "combat", "agility")
KINDS = ("investigate", "fight", "evade", "treachery")
TOKENS = {"skull", "cultist", "tablet", "elder_thing", "auto_fail", "elder_sign", "bless", "curse"}
SYMBOLS = ("skull", "cultist", "tablet", "elder_thing")
SLOTS = {"hand", "arcane", "accessory", "body", "ally", "tarot"}


def token_ok(t) -> bool:
    """A chaos token name: a symbol, or a number token as the bag names it
    ("1" for +1, "0", "-2")."""
    return t in TOKENS or (isinstance(t, str) and re.fullmatch(r"-?\d+", t) is not None)


# ----- checker helpers ------------------------------------------------------------------


def whole(value, c):
    if isinstance(value, bool) or not isinstance(value, int):
        return ["should be a whole number"]
    return []


def amount(value, c):
    return [], c.amount(value)


def flag(value, c):
    return [] if isinstance(value, bool) else ["should be true or false"]


def expression(value, c):
    return [], c.expr(value)


def skill_map(value, c):
    if not isinstance(value, dict) or not value:
        return ["should be an object like {\"intellect\": 1}"]
    problems = [f"unknown skill '{s}'" for s in value if s not in SKILLS]
    return problems, {k: c.amount(v, f".{k}") for k, v in value.items()}


def hurt_map(keys):
    def check(value, c):
        if not isinstance(value, dict) or not value:
            return [f"should be an object with {', '.join(keys)}"]
        problems = [f"unknown key '{k}' (use {', '.join(keys)})" for k in value if k not in keys]
        return problems, {k: c.amount(v, f".{k}") for k, v in value.items()}
    return check


def tokens_bonus(value, c):
    if not isinstance(value, dict) or set(value) != {"tokens", "value"}:
        return ["should be {\"tokens\": [...], \"value\": N}"]
    return [f"unknown token '{t}'" for t in value["tokens"] if not token_ok(t)] + whole(value["value"], c)


def counters(value, c):
    if not isinstance(value, dict) or not all(isinstance(v, int) and not isinstance(v, bool)
                                              for v in value.values()):
        return ["should be an object like {\"uses\": 3}"]
    return []


def slots(value, c):
    if not isinstance(value, dict):
        return ["should be an object like {\"ally\": 1}"]
    return [f"unknown slot '{s}'" for s in value if s not in SLOTS] + \
        [f"{s} should be a whole number" for s, n in value.items() if not isinstance(n, int)]


def icons(value, c):
    if not isinstance(value, dict):
        return ["should be an object"]
    problems = [f"unknown key '{k}' (use from, when, traits, per_damage, add)" for k in value
                if k not in ("from", "when", "traits", "per_damage", "add")]
    for target, source in value.get("from", {}).items():
        if target not in SKILLS + ("wild",) or (source not in SKILLS and source != "lowest_other"):
            problems.append(f"from: '{target}': '{source}' isn't a skill (or lowest_other)")
    problems += [f"when: unknown test kind '{k}'" for k in value.get("when", {}) if k not in KINDS + ("any",)]
    t = value.get("traits")
    if t is not None and (not isinstance(t, dict) or set(t) != {"traits", "wild"}):
        problems.append("traits: should be {\"traits\": [...], \"wild\": N}")
    if "per_damage" in value:
        problems += whole(value["per_damage"], c)
    out = dict(value)
    add = value.get("add")
    if add is not None:
        if not isinstance(add, dict):
            problems.append("add: should be an object like {\"wild\": \"turn.actions\"}")
        else:
            problems += [f"add: '{k}' isn't a skill (or wild)" for k in add if k not in SKILLS + ("wild",)]
            out["add"] = {k: c.amount(v, f".add.{k}") for k, v in add.items()}
    return problems, out


def tokens_effects(value, c):
    """{"skull": [effects], ...}: effects when that token is revealed."""
    if not isinstance(value, dict):
        return ["should be an object of token: [effects]"], value
    problems = [f"unknown token '{t}'" for t in value if not token_ok(t)]
    return problems, {t: c.effects(v, f".{t}") for t, v in value.items()}


def better(value, c):
    if not isinstance(value, dict) or "by" not in value or set(value) - {"by", "do"}:
        return ["should be {\"by\": N, \"do\": [...]}"], value
    return whole(value["by"], c), {"by": value["by"], "do": c.effects(value.get("do", []), ".do")}


TEST_KEYS = {
    "action", "skill", "base", "add_skill", "bonus", "auto", "instead", "damage_by_margin", "retry",
    "defeat", "success", "better", "tokens", "keep_if", "refund_use_if", "ready_if", "return_if",
    "discard_end", "return_tokens",
}


def test_part(value, c):
    """An ability's skill test: investigate, fight or evade."""
    if not isinstance(value, dict):
        return ["should be an object"], value
    problems = [f"unknown key '{k}'" for k in value if k not in TEST_KEYS]
    if value.get("action") not in ("investigate", "fight", "evade"):
        problems.append("'action' should be investigate, fight or evade")
    skills = value.get("skill", [])
    problems += [f"unknown skill '{s}'" for s in (skills if isinstance(skills, list) else [skills])
                 if s not in SKILLS]
    if value.get("add_skill") is not None and value["add_skill"] not in SKILLS:
        problems.append(f"unknown skill '{value['add_skill']}'")
    if "base" in value:
        problems += [f"base {p}" for p in whole(value["base"], c)]
    rt = value.get("return_tokens")
    if rt is not None and not (isinstance(rt, list) and all(x in ("bless", "curse") for x in rt)):
        problems.append("return_tokens should be a list of bless and/or curse")
    dbm = value.get("damage_by_margin")
    if dbm is not None and not (isinstance(dbm, list) and len(dbm) == 2 and all(isinstance(x, int) for x in dbm)):
        problems.append("damage_by_margin should be [low, high]")
    retry = value.get("retry")
    if retry is not None and (not isinstance(retry, dict) or set(retry) != {"bonus"}):
        problems.append("retry should be {\"bonus\": N}")
    out = dict(value)
    if "bonus" in value:   # a number, or an expression (Radiant Smite: "min(3, bag.bless)")
        out["bonus"] = c.amount(value["bonus"], ".bonus")
    if "success" in value:
        out["success"] = c.effects(value["success"], ".success")
    if "better" in value:
        p, out["better"] = better(value["better"], c)
        problems += [f"better {x}" for x in p]
    if "tokens" in value:
        p, out["tokens"] = tokens_effects(value["tokens"], c)
        problems += [f"tokens: {x}" for x in p]
    for key in ("keep_if", "refund_use_if", "ready_if", "return_if"):
        if key in value:
            out[key] = c.expr(value[key], f".{key}")
    return problems, out


def take(value, c):
    return hurt_map(("damage", "horror"))(value, c)


def seal(value, c):
    """Seal (when this asset enters play): {"tokens": [...] or "any", "except": [...],
    "max": N, "discard_empty": bool}. Takes the worst of those tokens for you
    (bless: as many as allowed); they go back in the bag when it leaves play."""
    if not isinstance(value, dict) or "tokens" not in value:
        return ["should be an object like {\"tokens\": [\"skull\", \"cultist\"]}"]
    problems = [f"unknown key '{k}' (use tokens, except, max, discard_empty)" for k in value
                if k not in ("tokens", "except", "max", "discard_empty")]
    toks = value["tokens"]
    if toks != "any":
        if not isinstance(toks, list):
            problems.append("tokens should be a list or \"any\"")
        else:
            problems += [f"unknown token '{t}'" for t in toks if not token_ok(t)]
    problems += [f"except: unknown token '{t}'" for t in value.get("except", []) if not token_ok(t)]
    if "max" in value:
        problems += whole(value["max"], c)
    return problems


def keep_cost(value, c):
    """{"when": "turn_end", "resources": 1}: pay it then or discard the card
    (Protective Incantation, Dark Ritual); "use": 1 spends a use instead."""
    if not isinstance(value, dict) or value.get("when") not in ("turn_start", "turn_end", "round_start"):
        return ["should be {\"when\": \"turn_start\", \"turn_end\" or \"round_start\", \"resources\": N}"]
    return [f"unknown key '{k}' (use when, resources, use)" for k in value if k not in ("when", "resources", "use")]


UNTIL = ("next_test", "turn_end", "phase_end", "round_end")
LASTING_EFFECTS = {"skill", "boost", "use_skill", "base_to", "no_tokens"}


def lasting(value, c):
    """{"until": "round_end", "do": [effects]}: effects that hold for a while.
    Their `if` is checked at each test (it can read `test`); amounts are
    worked out when the lasting effect starts."""
    if not isinstance(value, dict) or set(value) != {"until", "do"}:
        return ["should be {\"until\": ..., \"do\": [...]}"], value
    until = value["until"] if isinstance(value["until"], list) else [value["until"]]
    problems = [f"until: '{u}' should be one of {', '.join(UNTIL)}" for u in until if u not in UNTIL]
    saved = c._names
    c._names = saved | TEST
    try:
        do = c.effects(value["do"], ".do")
    finally:
        c._names = saved
    problems += [f"do: '{e.name}' can't be lasting (use {', '.join(sorted(LASTING_EFFECTS))})"
                 for e in do if e.name not in LASTING_EFFECTS]
    problems += ["do: no_tokens can't have an 'if'" for e in do if e.name == "no_tokens" and e.cond is not None]
    return problems, {"until": until, "do": do}


def use_skill(value, c):
    """{"intellect": ["combat", "agility"]}: use intellect in place of those."""
    if not isinstance(value, dict) or not all(isinstance(v, list) for v in value.values()):
        return ["should be an object like {\"intellect\": [\"combat\", \"agility\"]}"]
    return [f"unknown skill '{s}'" for k, v in value.items() for s in [k, *v] if s not in SKILLS]


# ----- the vocabulary --------------------------------------------------------------------

TEST = {"test"}
# What happened this turn / this round (Run.turn_h, Run.round_h).
HISTORY = {"actions", "tests", "passed", "attacks_passed", "evades_passed", "enemies_defeated",
           "defeated_health", "cards_played", "treacheries"}
VOCAB = Vocabulary(
    game="ahlcg",
    triggers={
        "constant": TEST,            # always on while in play (bonuses: skill, health, sanity, token)
        "action": TEST,              # an action on an asset, or a test event (test: in its test part)
        "play": set(),               # an event played for its effect
        "enter": set(),              # this asset enters play
        "round_start": set(),        # start of the round, before the turn (refill uses)
        "turn_start": set(),         # when your turn begins
        "during_test": TEST,         # spend resources or uses during a test for +skill
        "committed": TEST,           # this card was committed; after the test resolves
        "after_test": TEST,          # after a test passes or fails
        "token_revealed": TEST | {"token"},
        "would_fail": TEST,          # a test would fail (events in hand)
        "enemy_defeated": set(),     # after you defeat an enemy
        "would_take_damage": {"damage", "horror", "lethal", "cancelled"},
        "damage_taken": set(),       # after you take damage and/or horror
        "enemy_attack": set(),       # an enemy attacks you (cancel it)
        "attacked": set(),           # after an enemy attack damages you
        "treachery": set(),          # the round's treachery test is about to happen (cancel it)
        "card_played": {"played"},   # after you play another card
        "commit": TEST,              # this card was just committed, before the token (Promise of Power)
        "before_reveal": TEST,       # just before revealing a token (Grotesque Statue: best_of)
        "round_end": set(),          # upkeep (Priest of Two Faiths)
    },
    names={"hand", "resources", "damage", "horror", "health_left", "sanity_left", "uses", "exhausted",
           "turn", "round", "base", "main_skill", "in_turn", "actions_left", "bag", "enemy", "sealed", "difficulty"},
    functions={},
    fact_names=TEST,                 # commit_if reads the test
    attrs={"test": {"kind", "skill", "passed", "margin", "source", "traits", "token", "revealed", "difficulty",
                    "base", "total"},
           "played": {"traits", "type", "cost", "name", "title"},
           "turn": HISTORY, "round": HISTORY, "base": set(SKILLS),
           "bag": {"bless", "curse", "size"}, "enemy": {"health", "damage", "horror"}},
    costs={
        "actions": whole,            # actions it takes (default 1; 0 for fast abilities)
        "resources": whole,
        "use": whole,                # uses (counters) spent from this card
        "exhaust": flag,
        "play": flag,                # an event: play it (pay its cost, discard it)
        "discard_self": flag,        # discard this card after using it
    },
    effects={
        "resources": amount, "draw": amount, "clues": amount, "damage": amount, "actions": amount,
        "heal": hurt_map(("damage", "horror", "either")), "take": take,
        "skill": skill_map, "health": amount, "sanity": amount, "token": tokens_bonus,
        "boost": amount, "rescue": amount, "cancel": amount,
        "cancel_attack": flag, "cancel_treachery": flag,
        "refill": flag, "heal_self": hurt_map(("damage", "horror", "either")),
        "return_to_hand": flag, "discard_self": flag, "end_turn": flag,
        "lasting": lasting, "use_skill": use_skill, "base_to": amount, "no_tokens": flag,
        # the chaos bag
        "bless": amount, "curse": amount, "remove_bless": amount, "remove_curse": amount,
        "release": amount, "bounce": flag, "lose_use": amount,
        # would_fail: fix the revealed token; before_reveal: reveal more, keep the best
        "redraw": flag, "cancel_token": flag, "flip_token": flag, "succeed": flag, "best_of": amount,
    },
    facts={
        "counters": counters, "slots": slots, "hand_size": whole, "extra_actions": whole,
        "start_resources": whole, "opening_hand": whole, "opening_play": flag, "cost": whole,
        "play_actions": whole, "discard_end": flag, "icons": icons, "commit_if": expression,
        "seal": seal, "keep_cost": keep_cost,
        "empty": lambda v, c: [] if v in ("discard", "hand") else ["should be discard or hand"],
    },
    fields={
        "test": test_part,
        "free": whole,               # free uses each round of a during_test ability with a cost
        "use_for": lambda v, c: [] if v in ("resources", "heal", "boost") else ["should be resources, heal or boost"],
    },
)


# Functions get the context; ctx.get("run") is the game (simulate.Run).
def controls(ctx, traits):
    """Another asset in play with one of these traits (Whitton Greene)."""
    run = ctx.get("run")
    me = ctx.get("self")
    traits = set(traits if isinstance(traits, (list, tuple, set)) else [traits])
    return any(ip is not me and ip.card.traits & traits for ip in run.play)


VOCAB.functions["controls"] = controls


def revealed(ctx, names):
    """How many of these tokens were revealed in this test (Token of Faith)."""
    test = ctx.get("test")
    names = set(names if isinstance(names, (list, tuple, set)) else [names])
    return sum(1 for t in getattr(test, "revealed", None) or () if t in names)


VOCAB.functions["revealed"] = revealed
