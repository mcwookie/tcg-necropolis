"""Arkham Horror LCG deck simulator (Monte Carlo).

Plays a deck solo, thousands of times, with a fixed "policy" for what to do,
and reports how often each kind of skill test would pass, how the hand and
resources hold up, when assets come into play and when weaknesses show up.
docs/SIMULATOR.md explains the model for players; this docstring is the map
for developers.

What is modelled, per run:

- Setup: 5 resources, a 5-card opening hand (weaknesses set aside and
  replaced), an optional mulligan, permanents in play.
- Each round: mythos (from round 2: an optional treachery test), the
  investigation phase (3 actions, chosen by the policy in Run.take_action),
  the enemy phase (at most one enemy attack, per the setting), upkeep
  (ready, draw 1, gain 1 resource, hand limit 8).
- Damage and horror (Run.hurt): from enemy attacks, failed treacheries,
  reshuffling and card costs. Cancel cards first, then soak on assets with
  health/sanity, then the investigator; defeat ends that game. Healing
  (Run.heal_with_ability, healing events) when the investigator runs low.
- Skill tests: base skill + bonuses from cards in play + committed icons
  (matching and wild) + resources spent on "pump" assets + a chaos token
  against the difficulty. Auto-fail always fails; the elder sign uses the
  investigator's printed "+N"; skull/cultist/tablet/elder thing count as a
  value the player chooses.
- Card text: cards listed in sim_effects.json (plus the server's own
  data/custom/ahlcg/sim_effects.json) get their effects; every other card
  still counts for its icons, cost and slots ("tier 1").

At the start of every turn, before acting, the run is "probed": for each
challenge (investigate, fight, evade, plain skill tests) and difficulty 1-6,
the exact chance of passing right now is worked out from the chaos bag, with
the cards in play, the commit policy and the hand as it is, without changing
anything. Averaging those gives the chance-to-pass table with far less noise
than counting passes and fails.

Not modelled: the encounter deck beyond one treachery test and one enemy
attack a round, enemy keywords, locations and movement, investigator abilities
(other than the elder sign), multiplayer, taboo lists, customizable upgrades.
Bless and curse tokens and sealing change the bag during a run (Run.bag,
Run.bless/curse); _bag_table works out exact pass chances for them.
"""

import dataclasses
import functools
import random
import re
import time
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from tcgnecro.deckbuilder.effects import (EMPTY, WILD, Ability, Context, Entry, Lasting, LastingEffects,
                                          compile_entry, resolve, summary)
from tcgnecro.deckbuilder.effects import run as run_effects
from tcgnecro.deckbuilder.effects.loader import load_table
from tcgnecro.deckbuilder.model import Deck, DeckCard, Pool
from tcgnecro.deckbuilder.simulate import (Cell, SimChart, SimNotes, SimReport, SimSection, SimSetting,
                                          SimStats, SimTable, band, pct)
from tcgnecro.games import custom
from tcgnecro.games.ahlcg import sim_convert, sim_handlers  # noqa: F401  (handlers register themselves)
from tcgnecro.games.ahlcg.sim_vocab import TOKENS, VOCAB

HERE = Path(__file__).parent
SKILLS = ("willpower", "intellect", "combat", "agility")
ACTION_SKILL = {"investigate": "intellect", "fight": "combat", "evade": "agility"}
SYMBOLS = ("skull", "cultist", "tablet", "elder_thing")
TOKEN_ALIASES = {
    "elderthing": "elder_thing", "elder-thing": "elder_thing", "autofail": "auto_fail",
    "auto-fail": "auto_fail", "tentacle": "auto_fail", "eldersign": "elder_sign",
    "elder-sign": "elder_sign", "star": "elder_sign",
}
DIFFICULTIES = (1, 2, 3, 4, 5, 6)
AUTO = 99                 # skill value standing for "automatically succeeds"
BASE_SLOTS = {"hand": 2, "arcane": 2, "accessory": 1, "body": 1, "ally": 1, "tarot": 1}
HAND_LIMIT = 8
# Challenge key -> (label, action or None for a plain skill test, skill)
CHALLENGES = {
    "investigate": ("Investigate", "investigate", "intellect"),
    "fight": ("Fight", "fight", "combat"),
    "evade": ("Evade", "evade", "agility"),
    "willpower": ("Willpower test", None, "willpower"),
    "agility": ("Agility test", None, "agility"),
    "combat": ("Combat test", None, "combat"),
    "intellect": ("Intellect test", None, "intellect"),
}
UNIT = {"investigate": ("clue", "clues"), "fight": ("damage", "damage"), "evade": ("evade", "evades")}
# Commit policy -> the chance of passing to commit up to (None: never commit;
# 1.0: as sure as the bag allows, since auto-fail can't be beaten).
COMMIT_GOAL = {"p50": 0.5, "p75": 0.75, "max": 1.0, "none": None}
COMMIT_LABELS = {"p50": "Until a 50% chance of passing", "p75": "Until a 75% chance of passing",
                 "max": "Until passing is as sure as it gets", "none": "Never"}
# How much the policy values each kind of reward when choosing how to act.
WEIGHTS = {"clues": 1.0, "damage": 1.0, "evades": 1.0, "resources": 0.3, "draw": 0.5, "actions": 0.8}

# ----- effects data ------------------------------------------------------------------
#
# Effects are data in the card effects engine's format (deckbuilder/effects):
# abilities with when / if / cost / do. sim_vocab.py has Arkham's triggers,
# costs and effects; this module fires the triggers and applies the effects.

GAINS = ("resources", "draw", "clues", "damage", "actions", "heal", "take")
HAND_TRIGGERS = ("play", "action", "enemy_defeated", "would_fail", "after_test", "would_take_damage",
                 "enemy_attack", "attacked", "treachery")


def check_entry(code: str, e) -> list[str]:
    """Problems with one card's effects entry (old-format entries are
    converted first, as when they load)."""
    if isinstance(e, dict) and sim_convert.is_old(e):
        try:
            e = sim_convert.convert(e)
        except ValueError as x:
            return [f"{code} ({e.get('name', '?')}): {x}"]
    return compile_entry(VOCAB, code, e)[1]


def entry(raw: dict, code: str = "test") -> Entry:
    """One effects entry compiled (old-format entries converted first); for
    tests and tools. Raises ValueError if it has problems."""
    if isinstance(raw, dict) and sim_convert.is_old(raw):
        raw = sim_convert.convert(raw)
    e, problems = compile_entry(VOCAB, code, {"name": code, **raw})
    if problems:
        raise ValueError("; ".join(problems))
    return e


def check_effects(effects: dict) -> list[str]:
    """Problems with an effects table, one message per problem (empty: fine)."""
    return [m for code, e in effects.items() if not code.startswith("_") for m in check_entry(code, e)]


def load_effects() -> tuple[dict[str, Entry], list[str]]:
    """The effects table, compiled: the bundled sim_effects.json with the
    server's data/custom/ahlcg/sim_effects.json laid over it (an entry there
    replaces the bundled one; null removes it). Returns (effects, warnings);
    entries with problems are left out and reported."""
    return load_table(VOCAB, HERE / "sim_effects.json", custom.custom_dir("ahlcg") / "sim_effects.json",
                      upgrade=sim_convert.upgrade)


@functools.cache
def load_bags() -> list[dict]:
    """The bags in chaos_bags.toml (read once; it ships with the code)."""
    with open(HERE / "chaos_bags.toml", "rb") as f:
        return tomllib.load(f)["bags"]


def parse_tokens(text: str) -> tuple[list, list[str]]:
    """'+1 0 -1 skull auto_fail' -> (tokens, problems). A token is a number or
    one of the symbol names."""
    out, problems = [], []
    for word in re.split(r"[\s,]+", text.strip().lower()):
        if not word:
            continue
        word = TOKEN_ALIASES.get(word, word).replace("−", "-")
        if re.fullmatch(r"[+-]?\d+", word):
            out.append(int(word))
        elif word in TOKENS:
            out.append(word)
        else:
            problems.append(f"Unknown chaos token '{word}'")
    return out, problems


class TestInfo:
    """What expressions see as `test`: the test being made or just made."""

    __slots__ = ("kind", "skill", "passed", "margin", "source", "traits", "token", "revealed", "difficulty", "base",
                 "total")

    def __init__(self, kind=None, skill=None, passed=None, margin=None, source=None, traits=None, token=None,
                 revealed=None, difficulty=None, base=None, total=None):
        self.kind, self.skill, self.passed, self.margin = kind, skill, passed, margin
        self.source, self.traits, self.token = source, traits if traits is not None else set(), token
        self.revealed = revealed if revealed is not None else ([token] if token else [])
        self.difficulty, self.base, self.total = difficulty, base, total


def _do_summary(effects: list) -> dict:
    """What a `do` list gives, as plain numbers ({"resources": 3, "heal_damage": 1...})."""
    return summary(effects)


def _amount(effects: list, name: str, ctx=None) -> int:
    """The total of one effect in a `do` list (expressions evaluated)."""
    return sum(e.amount(ctx) for e in effects if e.name == name and (e.cond is None or e.cond(ctx)))


def _event_ability(c) -> Ability | None:
    """The ability an event is played for (its cost is playing it)."""
    for ab in c.fx.abilities:
        if ab.when == "play" or ab.cost.get("play"):
            return ab
    return None


# ----- cards ---------------------------------------------------------------------------


@dataclass(eq=False)
class SimCard:
    id: str
    name: str            # with level, as the deck builder shows it
    title: str           # printed name (uniqueness)
    type: str            # asset, event, skill, weakness or other
    cost: int
    icons: dict          # skill -> icons that count for it (matching + wild)
    slots: list
    traits: set
    fast: bool
    max_one: bool
    unique: bool
    permanent: bool
    fx: Entry            # compiled effects entry (EMPTY when there is none)
    modelled: bool       # has an effects entry, or no text beyond its icons
    health: int = 0      # soak on assets
    sanity: int = 0

    def __post_init__(self):
        if not isinstance(self.fx, Entry):   # a raw entry (tests): compile it
            self.fx = entry(self.fx, self.id) if self.fx else EMPTY
        fx = self.fx
        # The abilities the hot paths look at, picked out once.
        self.constants = fx.on("constant")
        self.pump_abilities = fx.on("during_test")
        self.action_abilities = fx.on("action")
        self.committed = fx.on("committed")
        self.test_reactions = [ab for ab in fx.abilities if ab.when in ("after_test", "token_revealed")]
        self._relevant = {}
        self.event_ability = _event_ability(self) if self.type == "event" else None
        self.uses = fx.fact("counters", {}).get("uses", 0)
        pump = fx.on("during_test")
        self.free = pump[0].get("free", 0) if pump else 0
        # Whether the event does something when played (the mulligan keeps it).
        ab = self.event_ability
        self.event_gains = bool(ab) and (ab.when in ("play", "action") or any(
            e.name in GAINS and not e.dynamic for e in ab.do))
        # Played (or used) for a lasting boost: the policy weighs these before a test.
        self.boost_play = ab if ab is not None and ab.when == "play" and _has_lasting(ab.do) else None
        self.boost_actions = [a for a in self.action_abilities if a.get("use_for") == "boost"]
        self.bag_play = ab is not None and ab.when == "play" and any(e.name in BAG_EFFECTS for e in ab.do)

    def relevant(self, action: str) -> float:
        """How much the policy wants this asset in play when its spare
        actions go to `action` (higher first)."""
        r = self._relevant.get(action)
        if r is None:
            r = self._relevant[action] = self._relevance(action)
        return r

    def _relevance(self, action: str) -> float:
        fx = self.fx
        if fx.fact("extra_actions"):
            return 4
        skill = ACTION_SKILL[action]
        probe = Context(None, test=TestInfo(kind=action, skill=skill, source=WILD, traits=WILD))
        for ab in fx.on("action"):
            if ab.get("test", {}).get("action") == action:
                return 3
        for ab in fx.on("constant"):
            for e in ab.do:
                if e.name != "skill":
                    continue
                if e.cond is None:
                    if e.value.get(skill):
                        return 3
                elif _could(e.cond, probe) and e.value:
                    return 3
        for ab in fx.on("during_test"):
            if ab.cond is None or _could(ab.cond, probe.child(test=TestInfo(kind=WILD, skill=skill, source=WILD,
                                                                             traits=WILD), hand=WILD)):
                return 3
        for ab in fx.abilities:
            if ab.when in ("after_test", "token_revealed", "damage_taken", "enemy_attack", "attacked", "enter") \
                    or (ab.when == "turn_start" and any(e.name != "heal_self" for e in ab.do)) \
                    or (ab.when == "action" and ab.get("use_for") == "resources"):
                return 2
        return 1 if fx else 0.5


BAG_EFFECTS = ("bless", "curse", "remove_bless", "remove_curse")


def _has_lasting(effects: list) -> bool:
    return any(e.name == "lasting" for e in effects)


def _could(cond, ctx) -> bool:
    """Whether a condition could hold, with unknown parts wild."""
    try:
        return bool(cond(ctx))
    except (KeyError, TypeError):
        return False


def _traits(src) -> set:
    """Traits of what a test is on: an InPlay, a SimCard (an event), or None."""
    if src is None:
        return set()
    return src.card.traits if isinstance(src, InPlay) else src.traits


_TRIVIAL = re.compile(r"(Max 1 committed per skill test\.|Fast\.|<[^>]+>|\s)+")


def _slots(raw: dict) -> list[str]:
    out = []
    for part in (raw.get("real_slot") or "").split("."):
        part = part.strip().lower()
        if not part:
            continue
        m = re.fullmatch(r"(\w+) x(\d)", part)
        out += [m.group(1)] * int(m.group(2)) if m else [part]
    return out


def sim_card(card: DeckCard, effects: dict) -> SimCard:
    raw = card.raw
    text = raw.get("text") or ""
    fx = effects.get(card.id, EMPTY)
    kind = card.get("kind")
    ctype = "weakness" if kind == "weakness" else raw.get("type_code", "other")
    if ctype not in ("asset", "event", "skill", "weakness"):
        ctype = "other"
    wild = raw.get("skill_wild") or 0
    icons = {s: (raw.get(f"skill_{s}") or 0) + wild for s in SKILLS}
    cost = fx.fact("cost", raw.get("cost"))
    return SimCard(
        id=card.id, name=card.name, title=raw.get("name", card.name), type=ctype,
        cost=cost if isinstance(cost, int) and cost > 0 else 0,
        icons=icons, slots=_slots(raw),
        traits={t.strip() for t in (raw.get("traits") or "").split(".") if t.strip()},
        fast=bool(re.search(r"\bFast\.", text)),
        max_one="Max 1 committed per skill test" in text,
        unique=bool(raw.get("is_unique")), permanent=bool(raw.get("permanent")),
        fx=fx, modelled=card.id in effects or not _TRIVIAL.sub("", text),
        health=_int(raw.get("health")) if ctype == "asset" else 0,
        sanity=_int(raw.get("sanity")) if ctype == "asset" else 0,
    )


def _int(v) -> int:
    return v if isinstance(v, int) and v > 0 else 0


@dataclass
class Investigator:
    name: str
    skills: dict
    elder: int
    health: int = 8
    sanity: int = 8


def apply_icons_from(card: SimCard, inv: Investigator) -> SimCard:
    """A copy of card whose icons follow the investigator's skills, for cards
    like Defensive Stance ("gains [combat] icons equal to your [agility]")
    and Savant ("[wild] icons equal to your lowest other skill")."""
    rules = card.fx.fact("icons", {}).get("from")
    if not rules:
        return card
    icons = dict(card.icons)
    for target, source in rules.items():
        if target == "wild" and source == "lowest_other":
            for s in SKILLS:
                icons[s] += min(inv.skills[o] for o in SKILLS if o != s)
        elif target == "wild":
            for s in SKILLS:
                icons[s] += inv.skills[source]
        else:
            icons[target] += inv.skills[source]
    fields = {f.name: getattr(card, f.name) for f in dataclasses.fields(card)}
    return SimCard(**{**fields, "icons": icons})


def investigator(card: DeckCard) -> Investigator:
    raw = card.raw
    m = re.search(r"\[elder_sign\] effect: ?\+(\d+)", raw.get("text") or "")
    return Investigator(raw.get("name", card.name), {s: raw.get(f"skill_{s}") or 0 for s in SKILLS},
                        int(m.group(1)) if m else 0, _int(raw.get("health")) or 8, _int(raw.get("sanity")) or 8)


# ----- the simulation ------------------------------------------------------------------


@dataclass
class Setup:
    """Everything fixed for one simulation: the deck, the rules chosen on the
    form, and the chaos bag turned into a pass-chance table."""

    inv: Investigator
    cards: list               # one SimCard per copy in the deck
    action: str               # what spare actions go to
    difficulty: int
    treachery: str | None     # skill of the round's treachery test
    treachery_difficulty: int
    goal: float | None        # commit until this chance of passing (None: never)
    mulligan: bool
    enemy_health: int
    weakness_actions: int
    rounds: int
    challenges: list
    bag: list                 # (name, modifier, auto_fail)
    enemy_attacks: str = "never"   # engaged, always or never
    attack: tuple = (1, 1)         # (damage, horror) per enemy attack
    treachery_hurt: tuple = (0, 0) # (damage, horror) on a failed treachery test
    bag_label: str = ""
    pass_table: list = field(default_factory=list)

    OFFSET = 40

    def __post_init__(self):
        n = len(self.bag)
        self.pass_table = []
        for gap in range(-self.OFFSET, self.OFFSET + 1):
            ok = sum(1 for _, mod, fail in self.bag if not fail and gap + mod >= 0)
            self.pass_table.append(ok / n if n else 0.0)
        # The best chance the bag allows (auto-fail always fails); a goal
        # above it means "as sure as it gets".
        if self.goal is not None:
            self.goal = min(self.goal, max(self.pass_table))

    def pass_chance(self, gap: int, mods: tuple = ()) -> float:
        """Chance a test passes when skill - difficulty = gap, before the token.
        `mods` is ((token, extra), ...) from cards like Ritual Candles that
        change what some tokens are worth."""
        table = self.pass_table if not mods else self._modded_table(mods)
        return table[max(0, min(len(table) - 1, gap + self.OFFSET))]

    def _modded_table(self, mods: tuple) -> list:
        cache = self.__dict__.setdefault("_tables", {})
        if mods not in cache:
            extra = dict(mods)
            n = len(self.bag)
            cache[mods] = [sum(1 for name, mod, fail in self.bag if not fail and gap + mod + extra.get(name, 0) >= 0)
                           / n if n else 0.0 for gap in range(-self.OFFSET, self.OFFSET + 1)]
        return cache[mods]


class InPlay:
    __slots__ = ("card", "uses", "exhausted", "free", "discard_end", "damage", "horror", "sealed")

    def __init__(self, card: SimCard):
        self.card = card
        self.uses = card.uses
        self.exhausted = False
        self.free = card.free
        self.discard_end = bool(card.fx.fact("discard_end"))   # discard at the end of the round
        self.damage = self.horror = 0
        self.sealed: list = []     # chaos tokens sealed here: (name, modifier, auto_fail)


BLESS = ("bless", 2, False)
CURSE = ("curse", -2, False)
MAX_BLESS_CURSE = 10   # of each, in the bag and sealed on cards


def _bag_table(normal: tuple, bless: int, curse: int, offset: int) -> list:
    """Pass chance for each gap (skill - difficulty, from -offset to offset)
    with these normal tokens ((modifier, auto_fail), ...) and bless and curse
    tokens in the bag. Bless (+2) and curse (-2) reveal another token, without
    putting themselves back, so this recurses over what's left."""
    memo = {}
    mods = sorted(m for m, fail in normal if not fail)
    n_normal = len(normal)

    def passing(g):   # normal tokens that pass at gap g
        lo, hi = 0, len(mods)
        while lo < hi:   # first modifier with g + m >= 0
            mid = (lo + hi) // 2
            if g + mods[mid] >= 0:
                hi = mid
            else:
                lo = mid + 1
        return len(mods) - lo

    def p(g, b, c):
        key = (g, b, c)
        if key in memo:
            return memo[key]
        total = n_normal + b + c
        if total == 0:
            r = 1.0 if g >= 0 else 0.0
        else:
            r = passing(g)
            if b:
                r += b * p(g + 2, b - 1, c)
            if c:
                r += c * p(g - 2, b, c - 1)
            r /= total
        memo[key] = r
        return r

    return [p(g, bless, curse) for g in range(-offset, offset + 1)]


class Stats:
    """Totals gathered over all runs, turned into the report."""

    def __init__(self, setup: Setup, runs: int):
        r = setup.rounds
        self.runs = runs
        self.probe = {c: {d: 0.0 for d in DIFFICULTIES} for c in setup.challenges}
        self.probe_round = {c: [0.0] * r for c in setup.challenges}
        self.hand = [[] for _ in range(r)]
        self.resources = [[] for _ in range(r)]
        self.progress = [[] for _ in range(r)]
        self.defeats = []
        self.actions = Counter()
        self.tests = self.passes = 0
        self.treachery_tests = self.treachery_passes = 0
        self.short = 0             # tests below target with nothing to commit
        self.low_hand = 0          # turns starting with 0-1 cards
        self.stuck = 0             # turns with an asset you can't afford
        self.reshuffles = 0        # runs that drew through the deck
        self.assets: dict[str, list] = {}
        self.weaknesses: dict[str, list] = {}
        self.alive = [0] * r       # games still going at the start of each round
        self.damage = [[] for _ in range(r)]   # on the investigator, at the end of each round
        self.horror = [[] for _ in range(r)]
        self.defeated: list[int] = []          # round of defeat, per defeated game
        self.soaked = 0            # damage and horror put on assets
        self.healed = 0
        self.cancelled = 0         # damage, horror and attacks cancelled
        self.attacks = 0
        self.lost_assets = Counter()   # assets defeated by damage or horror


HISTORY = ("actions", "tests", "passed", "attacks_passed", "evades_passed", "enemies_defeated",
           "defeated_health", "cards_played", "treacheries")


class ArkhamLasting(LastingEffects):
    """Lasting effects with their amounts fixed when they start (Fight or
    Flight's X is the horror on you then; Momentum's is that test's margin).
    Each held item gets `frozen` [(effect, amount)] and `born` (the number of
    tests started when it began), so "your next skill test" means a test
    that starts after it."""

    def __init__(self, run):
        super().__init__()
        self.run = run

    def add(self, item: Lasting):
        ctx = item.ctx if item.ctx is not None else self.run.ctx()
        item.frozen = [(e, e.amount(ctx)) for e in item.effects]
        item.born = self.run.tests_started
        super().add(item)
        self.changed()

    def expire(self, event: str) -> list:
        gone = super().expire(event)
        if gone:
            self.changed()
        return gone

    def after_test(self, started: int):
        """A test that was the `started`th has ended: drop "next test" effects
        that were already held when it began."""
        if self.items:
            self.items = [x for x in self.items if not ("next_test" in x.until and x.born < started)]
            self.changed()

    def changed(self):
        """Keep Run.no_tok (checked on every pass chance) up to date."""
        self.run.no_tok = any(e.name == "no_tokens" and e.cond is None for x in self.items for e, _ in x.frozen)

    def effects(self, name: str, ctx):
        """(amount) of each held effect called `name` whose `if` holds in ctx."""
        for x in self.items:
            for e, value in x.frozen:
                if e.name == name and (e.cond is None or e.cond(ctx)):
                    yield value


class RunContext(Context):
    """What expressions in effects read during a game: the trigger's details
    (vars), then the run's state. `uses` and `exhausted` are the card's own."""

    __slots__ = ("run",)

    def __init__(self, run, vars: dict):
        self.vars = vars
        self.lookup = None
        self.run = run

    def get(self, name: str):
        v = self.vars
        if name in v:
            return v[name]
        r = self.run
        if name == "hand":
            return len(r.hand)
        if name == "resources":
            return r.resources
        if name == "damage":
            return r.damage
        if name == "horror":
            return r.horror
        if name == "health_left":
            return r.health_left()
        if name == "sanity_left":
            return r.sanity_left()
        if name == "run":
            return r
        if name == "turn":
            return r.turn_h
        if name == "round":
            return r.round_h
        if name == "base":
            return r.s.inv.skills
        if name == "main_skill":
            return ACTION_SKILL[r.s.action]
        if name == "in_turn":
            return r.in_turn
        if name == "actions_left":
            return max(0, r.actions_left - 1) if r.in_turn else 0
        if name == "difficulty":   # the spare action's difficulty (a location's shroud when investigating)
            return r.s.difficulty
        if name == "bag":
            return {"bless": r.bless, "curse": r.curse, "size": len(r.bag) + r.bless + r.curse}
        if name == "enemy":
            s = r.s
            return {"health": s.enemy_health, "damage": s.attack[0], "horror": s.attack[1]}
        me = v.get("self")
        if name == "uses":
            return me.uses if isinstance(me, InPlay) else 0
        if name == "exhausted":
            return me.exhausted if isinstance(me, InPlay) else False
        if name == "sealed":
            return len(me.sealed) if isinstance(me, InPlay) else 0
        return None

    def child(self, **vars):
        return RunContext(self.run, {**self.vars, **vars})


class Run:
    """One game. Methods follow the order of a round."""

    def __init__(self, setup: Setup, rng: random.Random, stats: Stats):
        self.s, self.rng, self.stats = setup, rng, stats
        self.deck = [c for c in setup.cards if not c.permanent]
        rng.shuffle(self.deck)
        self.hand: list[SimCard] = []
        self.discard: list[SimCard] = []
        self.play = [InPlay(c) for c in setup.cards if c.permanent]
        self.resources = 5 + sum(ip.card.fx.fact("start_resources", 0) for ip in self.play)
        self.round = 0
        self.pending = 0           # actions owed to weaknesses
        self.bonus_actions = 0
        self.end_turn = False
        self.in_turn = False
        self.enemy_damage = 0
        self.progress = 0          # clues, damage or evades so far
        self.defeats = 0
        self.damage = self.horror = 0   # on the investigator
        self.defeated = None       # round the investigator was defeated
        self.handled = 0           # enemies defeated or evaded this round
        self.reshuffled = False
        self.first_asset: dict[str, int] = {}
        self.first_weakness: dict[str, int] = {}
        # The chaos bag as it is now: normal tokens (sealing takes some out), and
        # how many bless and curse tokens are in it.
        self.bag = [t for t in setup.bag if t[0] not in ("bless", "curse")]
        self.bless = sum(1 for t in setup.bag if t[0] == "bless")
        self.curse = sum(1 for t in setup.bag if t[0] == "curse")
        self._full = len(self.bag)  # normal tokens when none are sealed
        self._plain = not (self.bless or self.curse)   # the bag is as Setup has it: use its table
        self._tidies = any(c.fx.facts.get("seal") or c.fx.facts.get("empty") for c in setup.cards)
        self._keeps = any(c.fx.facts.get("keep_cost") for c in setup.cards)
        self._table = None          # pass-chance table for the bag as it is now
        self.lasting = ArkhamLasting(self)
        self.no_tok = False        # a lasting "do not reveal chaos tokens" is held (Will to Survive)
        self.tests_started = 0
        self.turn_h = dict.fromkeys(HISTORY, 0)    # what happened this turn ("turn.actions")
        self.round_h = dict.fromkeys(HISTORY, 0)   # ... and this round
        self.actions_left = 0      # during the turn: actions left, counting the one being taken
        self._handlers = any(c.fx.handler is not None for c in setup.cards)
        self._slots = None         # _slot_state cache
        self._mods = None          # token_mods cache

    # ----- effects ------------------------------------------------------------

    def ctx(self, me=None, **vars) -> RunContext:
        vars["self"] = me
        return RunContext(self, vars)

    def apply(self, effect, value, ctx):
        """Carry out one effect (core.run calls this for each one in a `do`
        list). Effects that only mean something at one moment (boost, rescue,
        cancel...) are read there and do nothing here."""
        name = effect.name
        if name == "resources":
            if value:
                self.resources = max(0, self.resources + value)
        elif name == "draw":
            if value:
                self.draw(value)
        elif name == "clues":
            if value and self.s.action == "investigate":
                self.progress += value
        elif name == "damage":
            if value:
                self.deal(value)
        elif name == "actions":
            if value:
                self.bonus_actions += value
        elif name == "heal":
            self.heal(value.get("damage", 0), value.get("horror", 0), value.get("either", 0))
        elif name == "take":
            self.hurt(value.get("damage", 0), value.get("horror", 0))
        elif name == "end_turn":
            self.end_turn = self.end_turn or bool(value)
        elif name == "refill":
            me = ctx.get("self") if ctx is not None else None
            if isinstance(me, InPlay):
                me.uses = max(me.uses, me.card.uses)
        elif name == "heal_self":
            me = ctx.get("self") if ctx is not None else None
            if isinstance(me, InPlay):
                me.damage = max(0, me.damage - value.get("damage", 0))
                me.horror = max(0, me.horror - value.get("horror", 0))
                for _ in range(value.get("either", 0)):
                    if me.damage and (not me.horror or me.card.health - me.damage <= me.card.sanity - me.horror):
                        me.damage -= 1
                    elif me.horror:
                        me.horror -= 1
        elif name == "return_to_hand":
            if ctx is not None and value:
                ctx["returned"] = True
        elif name in ("bless", "curse"):
            return self.add_tokens(name, value)
        elif name in ("remove_bless", "remove_curse"):
            return self.remove_tokens(name[7:], value)
        elif name in ("release", "bounce", "lose_use"):
            me = ctx.get("self") if ctx is not None else None
            if not isinstance(me, InPlay):
                return 0
            if name == "release":
                return self.release(me, value)
            if name == "lose_use":
                me.uses = max(0, me.uses - value)
            elif value and me in self.play:   # bounce: back to your hand (The Chthonian Stone)
                self._leave(me, "hand")
                self._changed()
        return None

    def choose_target(self, spec, ctx):
        return spec

    def do(self, effects: list, ctx=None, me=None):
        """Carry out a `do` list (see core.run)."""
        if not effects:
            return ctx
        if ctx is None:
            ctx = self.ctx(me)
        return run_effects(effects, ctx, self)

    def can_pay(self, ab: Ability, ip: "InPlay | None") -> bool:
        cost = ab.cost
        if not cost:
            return True
        if cost.get("exhaust") and (ip is None or ip.exhausted):
            return False
        if cost.get("use") and (ip is None or ip.uses < cost["use"]):
            return False
        if cost.get("resources") and self.resources < cost["resources"]:
            return False
        return True

    def pay(self, ab: Ability, ip: "InPlay | None"):
        cost = ab.cost
        if not cost:
            return
        if ip is not None:
            ip.uses -= cost.get("use", 0)
            ip.exhausted = ip.exhausted or bool(cost.get("exhaust"))
        if cost.get("resources"):
            self.resources -= cost["resources"]

    def handle(self, when: str, cards, ctx=None):
        """Call the handlers of these cards (InPlay or SimCard) for `when`.
        Handlers are Python functions for cards data can't express, registered
        in sim_handlers.py; they get (run, card, when, ctx)."""
        for x in cards:
            fn = (x.card if isinstance(x, InPlay) else x).fx.handler
            if fn is not None:
                fn(self, x, when, ctx if ctx is not None else self.ctx(x))

    def _hand_event(self, when: str, ctx=None, extra=None) -> tuple:
        """The first event in hand that can be played for `when` now:
        (card, ability), or (None, None). `extra(card, ability)` adds the
        site's own test."""
        for c in self.hand:
            ab = c.event_ability
            if ab is None or ab.when != when or c.cost > self.resources:
                continue
            if ab.cond is not None and not ab.cond(ctx if ctx is not None else self.ctx()):
                continue
            if extra is not None and not extra(c, ab):
                continue
            return c, ab
        return None, None

    # ----- setup --------------------------------------------------------------

    def opening(self):
        for ip in self.play:   # permanents with Seal
            spec = ip.card.fx.facts.get("seal")
            if spec:
                self.seal(ip, spec)
        aside = []
        self._draw_opening(5 + sum(ip.card.fx.fact("opening_hand", 0) for ip in self.play), aside)
        if self.s.mulligan:
            out = [c for c in self.hand if not self._keep(c)]
            for c in out:
                self.hand.remove(c)
            self._draw_opening(len(out), aside)
            self.deck += out
        self.deck += aside
        self.rng.shuffle(self.deck)
        for c in list(self.hand):
            if c.fx.fact("opening_play") and c.type == "asset" and self._placeable(c) is not None:
                self.hand.remove(c)
                self._enter(c)

    def _draw_opening(self, n: int, aside: list):
        while n > 0 and self.deck:
            c = self.deck.pop()
            if c.type == "weakness":
                aside.append(c)
            else:
                self.hand.append(c)
                n -= 1

    def _keep(self, c: SimCard) -> bool:
        if c.type == "asset":
            return c.cost <= 4
        if c.type == "event" and c.event_gains:
            return True
        return c.icons[ACTION_SKILL[self.s.action]] > 0

    # ----- drawing and resources ---------------------------------------------

    def draw(self, n: int = 1):
        for _ in range(n):
            if not self.deck:
                if not self.discard:
                    return
                # Rules: shuffle the discard pile back in and take 1 horror.
                self.deck, self.discard = self.discard, []
                self.rng.shuffle(self.deck)
                self.reshuffled = True
                self.hurt(0, 1)
            c = self.deck.pop()
            if c.type == "weakness":
                self.pending += self.s.weakness_actions
                self.first_weakness.setdefault(c.name, self.round)
                self.discard.append(c)
            else:
                self.hand.append(c)

    # ----- damage and horror ----------------------------------------------------

    def _constant(self, name: str) -> int:
        """The total of a constant effect (health, sanity) from cards in play."""
        total = 0
        for ip in self.play:
            for ab in ip.card.constants:
                for e in ab.do:
                    if e.name == name:
                        if ab.cond is None and e.cond is None and not e.dynamic:
                            total += e.value
                        else:
                            ctx = self.ctx(ip)
                            if ab.ok(ctx) and (e.cond is None or e.cond(ctx)):
                                total += e.amount(ctx)
        return total

    def health_left(self) -> int:
        return self.s.inv.health + self._constant("health") - self.damage

    def sanity_left(self) -> int:
        return self.s.inv.sanity + self._constant("sanity") - self.horror

    def heal(self, damage: int = 0, horror: int = 0, either: int = 0):
        """Heal the investigator; `either` goes to whichever is closer to
        defeat."""
        for _ in range(either):
            if self.damage and (self.health_left() <= self.sanity_left() or not self.horror):
                damage += 1
            elif self.horror:
                horror += 1
        d, h = min(damage, self.damage), min(horror, self.horror)
        self.damage -= d
        self.horror -= h
        self.stats.healed += d + h

    def hurt(self, damage: int, horror: int, attack: bool = False):
        """Deal damage and horror to the investigator: cancel what the policy
        would cancel ("I've had worse..."), put what assets can soak on them,
        the rest on the investigator. Defeat ends the game."""
        if self.defeated or damage + horror <= 0:
            return
        lethal = damage >= self.health_left() or horror >= self.sanity_left()
        ctx = self.ctx(damage=damage, horror=horror, lethal=lethal, cancelled=0)
        # "When you are dealt damage and/or horror": cancel big or lethal hits.
        c, ab = self._hand_event("would_take_damage", ctx,
                                 lambda c, ab: damage + horror >= 2 or lethal)
        if c is not None:
            n = min(damage + horror, _amount(ab.do, "cancel", ctx))
            off_h = min(horror, n) if self.sanity_left() <= self.health_left() else max(0, n - damage)
            off_d = n - off_h
            damage, horror = damage - off_d, horror - off_h
            self.stats.cancelled += n
            ctx["cancelled"] = n
            self._play_event(c, ab, ctx)
        for kind, amount in (("damage", damage), ("horror", horror)):
            for _ in range(amount):
                ip = self._soak(kind)
                if ip is None:
                    setattr(self, kind, getattr(self, kind) + 1)
                    continue
                setattr(ip, kind, getattr(ip, kind) + 1)
                self.stats.soaked += 1
                limit = ip.card.health if kind == "damage" else ip.card.sanity
                if getattr(ip, kind) >= limit:   # the asset is defeated
                    self._leave(ip)
                    self.stats.lost_assets[ip.card.name] += 1
                    self._changed()
        if damage + horror > 0:
            for ip in list(self.play):   # Jim Culver, Bandages: "after you take damage and/or horror"
                for ab in ip.card.fx.on("damage_taken"):
                    if ip not in self.play or not self.can_pay(ab, ip):
                        continue
                    rctx = self.ctx(ip)
                    if not ab.ok(rctx):
                        continue
                    self.pay(ab, ip)
                    self.do(ab.do, rctx)
        if attack and damage + horror > 0:
            # Lesson Learned: "after you take damage from an enemy attack"
            c, ab = self._hand_event("attacked")
            if c is not None:
                self._play_event(c, ab)
        if self.health_left() <= 0 or self.sanity_left() <= 0:
            self.defeated = self.round or 1

    def _soak(self, kind: str) -> InPlay | None:
        """The asset to put 1 damage (or horror) on, or None for the
        investigator: one that survives it if possible (the one with the
        most room left), else one that doesn't when the investigator is
        running low."""
        room = []
        for ip in self.play:
            limit = ip.card.health if kind == "damage" else ip.card.sanity
            if limit:
                room.append((limit - getattr(ip, kind), ip))
        if not room:
            return None
        left, ip = max(room, key=lambda x: x[0])
        if left > 1:
            return ip
        mine = self.health_left() if kind == "damage" else self.sanity_left()
        return ip if mine <= 2 else None

    def enemy_attack(self):
        """One enemy attack: cancel it if a card can, else take its damage
        and horror."""
        self.stats.attacks += 1
        c, ab = self._hand_event("enemy_attack")   # Dodge, Infighting, On the Lam
        if c is not None:
            self._play_event(c, ab)
            self.stats.cancelled += 1
            return
        for ip in self.play:   # Suggestion
            for ab in ip.card.fx.on("enemy_attack"):
                if self.can_pay(ab, ip):
                    rctx = self.ctx(ip)
                    if not ab.ok(rctx):
                        continue
                    self.pay(ab, ip)
                    self.do(ab.do, rctx)
                    self.stats.cancelled += 1
                    self._tidy()
                    return
        damage, horror = self.s.attack
        self.hurt(damage, horror, attack=True)
        for ip in list(self.play):   # Guard Dog
            for ab in ip.card.fx.on("attacked"):
                if ip in self.play and self.can_pay(ab, ip):
                    rctx = self.ctx(ip)
                    if not ab.ok(rctx):
                        continue
                    self.pay(ab, ip)
                    self.do(ab.do, rctx)

    def deal(self, n: int):
        if self.s.action == "fight":
            self.progress += n
        self.enemy_damage += n
        if self.enemy_damage >= self.s.enemy_health:
            self.enemy_damage = 0
            self.defeats += 1
            self.handled += 1
            self._count("enemies_defeated")
            self._count("defeated_health", self.s.enemy_health)
            c, ab = self._hand_event("enemy_defeated")   # Evidence! and friends
            if c is not None:
                self._play_event(c, ab)
            for ip in list(self.play):   # Ancestral Token
                for ab in ip.card.fx.on("enemy_defeated"):
                    rctx = self.ctx(ip)
                    if self.can_pay(ab, ip) and ab.ok(rctx):
                        self.pay(ab, ip)
                        self.do(ab.do, rctx)

    # ----- cards in play ------------------------------------------------------

    def _changed(self):
        """The cards in play changed: drop the caches that depend on them."""
        self._slots = None
        self._mods = None
        self._table = None

    def token_mods(self) -> tuple:
        """((token, extra), ...): what cards in play add to some tokens."""
        if self._mods is None:
            extra = Counter()
            for ip in self.play:
                for ab in ip.card.constants:
                    for e in ab.do:
                        if e.name == "token" and (ab.cond is None or ab.ok(self.ctx(ip))):
                            for t in e.value["tokens"]:
                                extra[t] += e.value["value"]
            self._mods = tuple(sorted(extra.items()))
        return self._mods

    def chance(self, gap: int) -> float:
        if self.no_tok:
            return 1.0 if gap >= 0 else 0.0
        if self._plain:
            return self.s.pass_chance(gap, self.token_mods())
        table = self._table or self._bag_table()
        return table[max(0, min(len(table) - 1, gap + Setup.OFFSET))]

    # ----- the chaos bag ------------------------------------------------------

    def _bag_table(self) -> list:
        """The pass-chance table for the bag as it is now (shared by every
        game in the simulation through Setup)."""
        extra = dict(self.token_mods())
        normal = tuple(sorted((m + extra.get(n, 0), f) for n, m, f in self.bag))
        key = (normal, self.bless, self.curse)
        cache = self.s.__dict__.setdefault("_bag_tables", {})
        table = cache.get(key)
        if table is None:
            table = cache[key] = _bag_table(normal, self.bless, self.curse, Setup.OFFSET)
        self._table = table
        return table

    def _bag_changed(self):
        self._plain = not self.bless and not self.curse and len(self.bag) == self._full
        self._table = None

    def _sealed_count(self, name: str) -> int:
        return sum(1 for ip in self.play for t in ip.sealed if t[0] == name)

    def add_tokens(self, name: str, n: int) -> int:
        """Add up to n bless or curse tokens (10 of each at most, counting sealed
        ones). Returns how many went in."""
        have = self.bless if name == "bless" else self.curse
        n = max(0, min(n, MAX_BLESS_CURSE - have - self._sealed_count(name)))
        if n:
            if name == "bless":
                self.bless += n
            else:
                self.curse += n
            self._bag_changed()
        return n

    def remove_tokens(self, name: str, n: int) -> int:
        have = self.bless if name == "bless" else self.curse
        n = max(0, min(n, have))
        if n:
            if name == "bless":
                self.bless -= n
            else:
                self.curse -= n
            self._bag_changed()
        return n

    def _value(self, tok) -> float:
        """How good a token is for you (sealing takes the worst)."""
        name, mod, fail = tok
        return -100 if fail else mod

    def seal(self, ip: "InPlay", spec: dict):
        """Seal tokens from the bag on ip, as its Seal keyword says."""
        allowed, banned = spec["tokens"], set(spec.get("except", ()))
        most = spec.get("max", 1)
        for _ in range(most):
            if allowed != "any" and "bless" in allowed and self.bless:
                self.bless -= 1
                ip.sealed.append(BLESS)
            elif allowed != "any" and "curse" in allowed and self.curse:
                self.curse -= 1
                ip.sealed.append(CURSE)
            else:
                pick = [t for t in self.bag if (allowed == "any" or t[0] in allowed) and t[0] not in banned]
                if not pick:
                    break
                tok = min(pick, key=self._value)
                self.bag.remove(tok)
                ip.sealed.append(tok)
        self._bag_changed()

    def release(self, ip: "InPlay", n: int = 99) -> int:
        """Put up to n tokens sealed on ip back in the bag."""
        out = 0
        while ip.sealed and out < n:
            tok = ip.sealed.pop()
            if tok[0] == "bless":
                self.bless += 1
            elif tok[0] == "curse":
                self.curse += 1
            else:
                self.bag.append(tok)
            out += 1
        if out:
            self._bag_changed()
        return out

    def _leave(self, ip: "InPlay", to: str = "discard"):
        """ip leaves play (to the discard pile or the hand); its sealed tokens go
        back in the bag."""
        self.play.remove(ip)
        if ip.sealed:
            self.release(ip)
        (self.hand if to == "hand" else self.discard).append(ip.card)

    def _reveal(self, extra: dict) -> tuple[list, int, bool, int]:
        """Reveal from the bag: (token names revealed, total modifier, auto-fail,
        the last token's modifier). Bless and curse add their modifier and
        reveal another."""
        if not self.bless and not self.curse:
            if not self.bag:
                return [], 0, False, 0
            name, mod, fail = self.rng.choice(self.bag)
            mod += extra.get(name, 0)
            return [name], mod, fail, mod
        pool = self.bag + [BLESS] * self.bless + [CURSE] * self.curse
        names, total = [], 0
        while pool:
            tok = self.rng.choice(pool)
            name, mod, fail = tok
            mod += extra.get(name, 0)
            names.append(name)
            total += mod
            if name not in ("bless", "curse"):
                return names, total, fail, mod
            pool.remove(tok)
        return names, total, False, 0

    def icons(self, c: SimCard, skill: str, key: str, src=None) -> int:
        """c's icons for `skill` on a test of kind `key` (investigate, fight,
        evade, treachery), counting icons that depend on the test."""
        n = c.icons[skill]
        rules = c.fx.facts.get("icons") if c.fx else None
        if not rules:
            return n
        when = rules.get("when")
        if when:
            n += when.get(key, 0) + when.get("any", 0)
        it = rules.get("traits")
        if it and _traits(src) & set(it["traits"]):
            n += it["wild"]
        if rules.get("per_damage"):   # Rough: [wild] for every 2 damage on you
            n += -(-self.damage // rules["per_damage"])
        add = rules.get("add")
        if add:   # Hardboiled, Calculated Risk, Take the Initiative, Plan of Action
            ctx = self.ctx(test=TestInfo(kind=key, skill=skill, source=src, traits=_traits(src)))
            n += sum(resolve(add[k], ctx) for k in (skill, "wild") if k in add)
            n = max(0, n)
        return n

    def _after_play(self, c: SimCard):
        """'After you play a Spell card' (Heirloom of Hyperborea)."""
        for ip in self.play:
            for ab in ip.card.fx.on("card_played"):
                if ip.card is c:
                    continue
                ctx = self.ctx(ip, played=c)
                if ab.ok(ctx):
                    self.do(ab.do, ctx)

    def _slot_state(self) -> tuple[dict, dict]:
        """(capacity, used) per slot, cached until the cards in play change."""
        if self._slots is None:
            cap, used = dict(BASE_SLOTS), {}
            for ip in self.play:
                for slot, n in ip.card.fx.fact("slots", {}).items():
                    cap[slot] = cap.get(slot, 0) + n
                for slot in ip.card.slots:
                    used[slot] = used.get(slot, 0) + 1
            self._slots = (cap, used)
        return self._slots

    def _placeable(self, c: SimCard) -> list | None:
        """In-play cards to discard to make room for c ([] if there's room),
        or None if it can't be played (no room, or a unique copy in play)."""
        if c.unique and any(ip.card.title == c.title for ip in self.play):
            return None
        if not c.slots:
            return []
        cap, used = self._slot_state()
        drop = []
        for slot in set(c.slots):
            short = used.get(slot, 0) + c.slots.count(slot) - cap.get(slot, 0)
            if short <= 0:
                continue
            # Make room by discarding assets that have run out of uses.
            empty = [ip for ip in self.play if slot in ip.card.slots and ip.card.uses
                     and ip.uses <= 0 and ip not in drop]
            for ip in empty:
                if short <= 0:
                    break
                drop.append(ip)
                short -= ip.card.slots.count(slot)
            if short > 0:
                return None
        return drop

    def _enter(self, c: SimCard):
        ip = InPlay(c)
        self.play.append(ip)
        spec = c.fx.facts.get("seal")
        if spec:
            self.seal(ip, spec)
        if spec or c.fx.facts.get("empty"):
            self._tidies = True
        if c.fx.facts.get("keep_cost"):
            self._keeps = True
        self._changed()
        self.first_asset.setdefault(c.name, self.round)
        for ab in c.fx.on("enter"):
            ctx = self.ctx(ip)
            if ab.ok(ctx):
                self.do(ab.do, ctx)
        if c.fx.handler is not None:
            self.handle("enter", [ip])

    def skill_value(self, skill: str, action: str | None, swap: bool = True) -> int:
        """Base skill plus constant bonuses from cards in play and lasting
        effects. `swap`: also consider lasting "use X in place of" effects
        (Mind over Matter)."""
        v = self.s.inv.skills[skill]
        ctx = None
        if self.lasting.items:
            ctx = self.ctx(test=TestInfo(kind=action or "treachery", skill=skill))
            v = max([v, *self.lasting.effects("base_to", ctx)])
        for ip in self.play:
            abilities = ip.card.constants
            if not abilities:
                continue
            for ab in abilities:
                if not ab.plain:
                    if ctx is None:
                        ctx = self.ctx(test=TestInfo(kind=action or "treachery", skill=skill))
                    ctx.vars["self"] = ip
                    if not ab.ok(ctx):
                        continue
                for e in ab.do:
                    if e.name != "skill" or (e.cond is not None and not e.cond(ctx)):
                        continue
                    v += (resolve(e.value, ctx) if e.dynamic else e.value).get(skill, 0)
        if self.lasting.items:
            ctx.vars["self"] = None
            lasting = self.lasting
            v += sum(x.get(skill, 0) for x in lasting.effects("skill", ctx)) + sum(lasting.effects("boost", ctx))
            if swap:
                for sub in lasting.effects("use_skill", ctx):
                    for other, targets in sub.items():
                        if skill in targets:
                            v = max(v, self.skill_value(other, action, swap=False))
        return v


    # ----- choosing how to take an action ----------------------------------------

    def methods(self, action: str, actions_left: int = 3) -> list[dict]:
        """Ways to take a test action now: the basic action, abilities on cards
        in play, and test events in hand. Each is a dict with the skill used,
        its value before commits, and what it costs and gives."""
        skill = ACTION_SKILL[action]
        out = [{"value": self.skill_value(skill, action), "skill": skill, "ability": None, "test": {}}]
        for ip in self.play:
            for ab in ip.card.action_abilities:
                t = ab.fields.get("test")
                if not t or t["action"] != action or ab.cost.get("actions", 1) > actions_left:
                    continue
                if ab.cost.get("exhaust") and ip.exhausted:
                    continue
                if ab.cost.get("use") and ip.uses < ab.cost["use"]:
                    continue
                out.append(self._method(ab, action, source=ip))
        for c in self.hand:
            ab = c.event_ability
            if ab is None or ab.when != "action":
                continue
            t = ab.get("test")
            if t and t["action"] == action and c.cost <= self.resources + _do_summary(ab.do).get("resources", 0):
                out.append(self._method(ab, action, event=c))
        return out

    def _method(self, ab: Ability, action: str, source: InPlay | None = None, event: SimCard | None = None) -> dict:
        t = ab.get("test")
        skills = t.get("skill", ACTION_SKILL[action])
        best = None
        for skill in skills if isinstance(skills, list) else [skills]:
            v = self.skill_value(skill, action)
            if "base" in t:
                v += t["base"] - self.s.inv.skills[skill]
            if best is None or v > best[0]:
                best = (v, skill)
        value, skill = best
        if t.get("add_skill"):
            value += self.s.inv.skills[t["add_skill"]]
        bonus = t.get("bonus", 0)
        value += bonus if isinstance(bonus, int) else resolve(bonus, self.ctx(source))
        if t.get("auto"):
            value = AUTO
        return {"value": value, "skill": skill, "ability": ab, "test": t, "source": source, "event": event}

    def _score(self, m: dict, action: str, difficulty: int) -> float:
        t, ab = m["test"], m["ability"]
        p = 1.0 if t.get("auto") else self.chance(m["value"] - difficulty)
        reward = 0.0 if t.get("instead") or t.get("damage_by_margin") else 1.0
        if t.get("damage_by_margin"):
            reward += 2
        if t.get("defeat") and action == "fight":
            reward += max(1, self.s.enemy_health - self.enemy_damage)
        for k, v in _do_summary(t.get("success", [])).items():
            if k == "clues" and action != "investigate" or k == "damage" and action != "fight":
                continue
            w = WEIGHTS.get(k, 0) * (2 if k == "resources" and self.resources < 2 else 1)
            reward += w * v
        if "better" in t:
            reward += 0.3 * sum(WEIGHTS.get(k, 0) * v for k, v in _do_summary(t["better"]["do"]).items())
        cost = 0.05 * (ab.cost.get("use", 0) if ab else 0)
        if ab is not None and ab.do and any(e.name in BAG_EFFECTS for e in ab.do):   # Wicked Athame, Blessed Blade
            cost -= self._bag_value(ab.do, self.ctx(m.get("source"))) / self.BAG_HORIZON
        if m.get("event"):
            cost += 0.3 + 0.1 * m["event"].cost
            if t.get("return_if") is not None and t["return_if"](self.ctx(test=TestInfo(passed=False, margin=-1))):
                cost *= p
        return (p * reward - cost) / (ab.cost.get("actions", 1) if ab else 1)

    def best_method(self, action: str, difficulty: int, actions_left: int = 3) -> dict:
        return max(self.methods(action, actions_left), key=lambda m: self._score(m, action, difficulty))

    # ----- committing ---------------------------------------------------------------

    def _commit_candidates(self, skill: str, action: str | None, src=None) -> list[tuple[SimCard, int]]:
        """(card, icons) for cards in hand the policy is willing to commit,
        best first: skills, then events with nothing better to do, then
        assets that can't be played anyway."""
        key = action or "treachery"
        skills, events, assets = [], [], []
        ctx = None
        for c in self.hand:
            n = self.icons(c, skill, key, src)
            if n <= 0:
                continue
            cond = c.fx.facts.get("commit_if") if c.fx else None
            if cond is not None:
                if ctx is None:
                    ctx = self.ctx(test=TestInfo(kind=key, skill=skill, source=src, traits=_traits(src)))
                if not cond(ctx):
                    continue
            if c.type == "skill":
                skills.append((c, n))
            elif c.type == "event" and c.event_ability is None:
                events.append((c, n))
            elif c.type == "asset" and (self._placeable(c) is None
                                        or any(ip.card.title == c.title for ip in self.play)):
                assets.append((c, n))
        by_icons = lambda cn: -cn[1]  # noqa: E731
        return sorted(skills, key=by_icons) + sorted(events, key=by_icons) + sorted(assets, key=by_icons)

    def _pumps(self, skill: str, action: str | None, src=None) -> list[tuple]:
        """(card, value per activation, resource cost, max activations,
        ability) for assets that turn resources (or their own uses) into
        skill during a test."""
        key = action or "treachery"
        out = []
        ctx = None
        for ip in self.play:
            for ab in ip.card.pump_abilities:
                if ctx is None:
                    ctx = self.ctx(test=TestInfo(kind=key, skill=skill, source=src, traits=_traits(src)))
                ctx.vars["self"] = ip
                if not ab.ok(ctx):
                    continue
                cost = ab.cost
                if cost.get("exhaust") and ip.exhausted:
                    continue
                limit = ab.limit
                times = limit.get("max", 99) if isinstance(limit, dict) else 99
                if cost.get("exhaust"):
                    times = min(times, 1)
                if cost.get("use"):
                    times = min(times, ip.uses // cost["use"])
                out.append((ip, _amount(ab.do, "boost", ctx), cost.get("resources", 0), times, ab))
        return out

    def plan(self, skill: str, action: str | None, value: int, difficulty: int,
             prepared: tuple | None = None, src=None) -> tuple[int, list, list, bool]:
        """What the policy commits and spends to reach its chance of passing:
        (new value, cards to commit, pump activations [(InPlay, ability,
        from_pool)], short) where short means it wanted to commit but had
        nothing useful. Changes nothing. `prepared` is (candidates, pumps)
        when the caller plans several difficulties for the same skill and
        hand. `src` is what the test is on (an InPlay or an event), for cards
        that care."""
        goal = self.s.goal
        if goal is None:
            return value, [], [], False
        chance = self.chance

        def enough(v: int) -> bool:
            return chance(v - difficulty) >= goal - 1e-9

        if enough(value):
            return value, [], [], False
        cards, pumps = prepared or (self._commit_candidates(skill, action, src), self._pumps(skill, action, src))
        if not cards and not pumps:
            return value, [], [], True
        reserve = 0 if goal >= max(self.s.pass_table) - 1e-9 else 2
        # Hopeless even with everything? Keep the cards.
        spendable = max(0, self.resources - reserve)
        best = value + sum(n for _, n in cards)
        for ip, per, cost, times, _ab in pumps:
            free = ip.free if cost else 0
            n = times if not cost else min(times, free + spendable // cost)
            best += per * max(0, n)
        if best < difficulty:
            return value, [], [], False
        chosen, used_titles, spent = [], set(), []
        skills_first = [cn for cn in cards if cn[0].type == "skill"]
        others = [cn for cn in cards if cn[0].type != "skill"]

        def take(group):
            nonlocal value
            for c, n in group:
                if enough(value):
                    return
                if c.max_one and c.title in used_titles:
                    continue
                chosen.append(c)
                used_titles.add(c.title)
                value += n

        take(skills_first)
        pool = self.resources
        for ip, per, cost, times, ab in pumps:
            free = ip.free if cost else 0
            n = 0
            while not enough(value) and n < times:
                if cost and free > 0:
                    free -= 1
                    spent.append((ip, ab, False))
                elif not cost or pool - cost >= reserve:
                    pool -= cost
                    spent.append((ip, ab, True))
                else:
                    break
                value += per
                n += 1
        take(others)
        return value, chosen, spent, False

    # ----- tests --------------------------------------------------------------------

    def test(self, skill: str, action: str | None, value: int, difficulty: int,
             method: dict | None = None) -> tuple[bool, int]:
        """Commit, reveal a token, resolve. Returns (success, margin)."""
        t = method["test"] if method else {}
        ab = method["ability"] if method else None
        src = (method.get("source") or method.get("event")) if method else None
        key = action or "treachery"
        self.tests_started += 1
        started = self.tests_started
        if ab is not None and ab.do:   # the event's effect, or "as an additional cost, take 2 damage"
            self.do(ab.do, me=method.get("source"))
        if t.get("auto"):   # Toe to Toe, Cunning Distraction: no commits, no token
            new_value, cards, pumps, short = value, [], [], False
            name, success, total = None, True, difficulty
        else:
            new_value, cards, pumps, short = self.plan(skill, action, value, difficulty, src=src)
        if short:
            self.stats.short += 1
        for c in cards:
            self.hand.remove(c)
        for ip, pab, from_pool in pumps:
            cost = pab.cost
            if cost.get("use"):
                ip.uses -= cost["use"]
            if from_pool:
                self.resources -= cost.get("resources", 0)
            elif cost.get("resources"):
                ip.free -= 1
            if cost.get("exhaust"):
                ip.exhausted = True
            rest = [e for e in pab.do if e.name != "boost"]
            if rest:   # Keen Eye, Matchbox: the boost also lasts
                self.do(rest, self.ctx(ip, test=TestInfo(kind=key, skill=skill, source=src, traits=_traits(src))))
        revealed = []   # every token revealed in this test
        base = self.s.inv.skills[skill]
        for c in cards:   # "after you commit" (Promise of Power, Signum Crucis)
            for cab in c.fx.on("commit"):
                cctx = self.ctx(test=TestInfo(kind=key, skill=skill, source=src, traits=_traits(src),
                                              difficulty=difficulty, base=base))
                if cab.ok(cctx):
                    self.do(cab.do, cctx)
        if not t.get("auto"):
            mods = dict(self.token_mods())
            if self.no_tok:   # Will to Survive
                name, mod, auto_fail, last = None, 0, False, 0
            else:
                best = self._before_reveal(key, skill, src, new_value, difficulty) if self.s.goal is not None else 1
                names, mod, auto_fail, last = self._reveal(mods)
                for _ in range(best - 1):   # Grotesque Statue: reveal more, keep the best
                    other = self._reveal(mods)
                    if (not other[2], other[1]) > (not auto_fail, mod):
                        names, mod, auto_fail, last = other
                revealed += names
                name = names[-1] if names else None
            total = 0 if auto_fail else max(0, new_value + mod)
            success = not auto_fail and total >= difficulty
            if not success and not auto_fail and t.get("retry") and method.get("source") \
                    and not method["source"].exhausted:
                method["source"].exhausted = True
                names, mod, auto_fail, last = self._reveal(mods)
                revealed += names
                name = names[-1] if names else None
                total = 0 if auto_fail else max(0, new_value - resolve(t.get("bonus", 0), self.ctx())
                                                + t["retry"].get("bonus", 0) + mod)
                success = not auto_fail and total >= difficulty
            if not success and self.s.goal is not None:
                # Lucky!, Lucky Dice, Counterspell: "when you would fail a skill test"
                fctx = self.ctx(test=TestInfo(kind=key, skill=skill, source=src, traits=_traits(src), token=name,
                                              revealed=list(revealed), difficulty=difficulty, base=base,
                                              total=total))
                fixed = self._would_fail(fctx, new_value, mod, auto_fail, last, total, difficulty, mods)
                if fixed is not None:
                    success, total, more = fixed
                    if more:
                        revealed += more
                        name = more[-1]
        margin = total - difficulty

        if success:
            if action and t.get("defeat"):
                if action == "fight":
                    self.deal(max(1, self.s.enemy_health - self.enemy_damage))
                elif action == "evade":
                    self.progress += 1 if self.s.action == "evade" else 0
            elif action and not t.get("instead"):
                if t.get("damage_by_margin"):
                    lo, hi = t["damage_by_margin"]
                    self.deal(max(lo, min(hi, margin)))
                elif action == "investigate":
                    if self.s.action == "investigate":
                        self.progress += 1
                elif action == "fight":
                    self.deal(1)
                else:
                    self.progress += 1 if self.s.action == "evade" else 0
            better = t.get("better")
            self.do(better["do"] if better and margin >= better["by"] else t.get("success", []),
                    me=method.get("source") if method else None)
        info = TestInfo(kind=key, skill=skill, passed=success, margin=margin, source=src, traits=_traits(src),
                        token=name, revealed=revealed, difficulty=difficulty, base=base, total=total)
        for c in cards:
            returned = False
            for cab in c.committed:
                cctx = self.ctx(test=info)
                if cab.ok(cctx):
                    self.do(cab.do, cctx)
                    returned = returned or bool(cctx.vars.get("returned"))
            (self.hand if returned else self.discard).append(c)
        for ip in list(self.play):   # reactions: after a test passes or fails, after each token
            for rab in ip.card.test_reactions:
                for tok in (revealed or [None]) if rab.when == "token_revealed" else [name]:
                    rctx = self.ctx(ip, test=info, token=tok)
                    if not rab.ok(rctx) or not self.can_pay(rab, ip):
                        continue
                    self.pay(rab, ip)
                    self.do(rab.do, rctx)
        for tok in revealed:   # Control Variable: "after a [curse] token is revealed"
            hctx = self.ctx(test=info, token=tok)
            c, hab = self._hand_event("token_revealed", hctx)
            if c is not None:
                self._play_event(c, hab, hctx)
        tctx = self.ctx(method.get("source") if method else None, test=info, token=name) if t else None
        token_effects = [e for tok in revealed for e in t.get("tokens", {}).get(tok, [])] if t else []
        if method and method.get("source") is not None:
            source = method["source"]
            cost = ab.cost
            if cost.get("use") and not (t.get("refund_use_if") is not None and t["refund_use_if"](tctx)):
                source.uses -= cost["use"]
            if cost.get("exhaust") and not (t.get("ready_if") is not None and t["ready_if"](tctx)):
                source.exhausted = True
            if t.get("discard_end"):
                source.discard_end = True
            lose = cost.get("discard_self") or any(e.name == "discard_self" for e in token_effects) \
                or (t.get("keep_if") is not None and not t["keep_if"](tctx))
            if lose and source in self.play:
                self._leave(source)
                self._changed()
        rest = [e for e in token_effects if e.name != "discard_self"]
        if rest:   # Rite of Seeking, Shrivelling, Azure Flame
            self.do(rest, tctx)
        if success and action == "evade":
            self.handled += 1
        if self.bless or self.curse:   # revealed bless and curse tokens leave the bag
            keep = t.get("return_tokens", ()) if t else ()
            for tok in revealed:
                if tok in ("bless", "curse") and tok not in keep:
                    self.remove_tokens(tok, 1)
        self._tidy()
        self._count("tests")
        if success:
            self._count("passed")
            if action == "fight":
                self._count("attacks_passed")
            elif action == "evade":
                self._count("evades_passed")
        if self.lasting.items:
            self.lasting.after_test(started)
        if self._handlers:
            self.handle("after_test", [ip for ip in self.play if ip.card.fx.handler is not None],
                        self.ctx(test=info, token=name))
        self._after_test(info)
        return success, margin

    def _before_reveal(self, key, skill, src, value: int, difficulty: int) -> int:
        """How many tokens to reveal and choose from: an asset like Grotesque
        Statue is used when the chance of passing is below the commit goal."""
        if self.chance(value - difficulty) >= self.s.goal - 1e-9:
            return 1
        ctx = None
        for ip in self.play:
            for ab in ip.card.fx.on("before_reveal"):
                if not self.can_pay(ab, ip):
                    continue
                ctx = self.ctx(ip, test=TestInfo(kind=key, skill=skill, source=src, traits=_traits(src),
                                                 difficulty=difficulty, base=self.s.inv.skills[skill]))
                if not ab.ok(ctx):
                    continue
                n = _amount(ab.do, "best_of", ctx)
                if n > 1:
                    self.pay(ab, ip)
                    self.do([e for e in ab.do if e.name != "best_of"], ctx)
                    return n
        return 1

    def _would_fail(self, ctx, value, mod, auto_fail, last, total, difficulty, mods):
        """A test is about to fail: save it with a card if one can (assets
        first, then events in hand). Rescues, cancelling or flipping the token
        and "you succeed" are sure things and come first; a redraw (Lucky
        Dice) is a gamble taken last. Returns (success, total, more tokens
        revealed) or None."""

        def outcome(do):
            names = {e.name for e in do if e.cond is None or e.cond(ctx)}
            if "succeed" in names:
                return max(total, difficulty)
            if auto_fail and "cancel_token" not in names:
                return None
            t2 = total
            if "cancel_token" in names:
                t2 = max(0, value + mod - last)
            elif "flip_token" in names and last < 0:
                t2 = max(0, value + mod - 2 * last)
            if not auto_fail or "cancel_token" in names:
                t2 += _amount(do, "rescue", ctx)
            return t2 if t2 >= difficulty else None

        for ip in self.play:
            for ab in ip.card.fx.on("would_fail"):
                actx = RunContext(self, {**ctx.vars, "self": ip})
                if not self.can_pay(ab, ip) or not ab.ok(actx):
                    continue
                t2 = outcome(ab.do)
                if t2 is not None:
                    self.pay(ab, ip)
                    self.do(ab.do, actx)
                    return True, t2, []
        c, fab = self._hand_event("would_fail", ctx, lambda c, a: outcome(a.do) is not None)
        if c is not None:
            t2 = outcome(fab.do)
            self._play_event(c, fab, ctx)
            return True, t2, []
        redraw = None
        for ip in self.play:
            for ab in ip.card.fx.on("would_fail"):
                actx = RunContext(self, {**ctx.vars, "self": ip})
                if any(e.name == "redraw" for e in ab.do) and self.can_pay(ab, ip) and ab.ok(actx):
                    redraw = (ip, ab, actx)
                    break
            if redraw:
                break
        if redraw is None:
            c, fab = self._hand_event("would_fail", ctx, lambda c, a: any(e.name == "redraw" for e in a.do))
            if c is None:
                return None
            self._play_event(c, fab, ctx)
        else:
            ip, ab, actx = redraw
            self.pay(ab, ip)
            self.do(ab.do, actx)
        names, mod2, fail2, _ = self._reveal(mods)
        t2 = 0 if fail2 else max(0, value + mod - last + mod2)
        return (not fail2 and t2 >= difficulty), t2, names

    def _keep_costs(self, when: str):
        """Pay what cards ask to stay in play now (Protective Incantation: 1
        resource at the end of your turn), or discard them."""
        gone = []
        for ip in self.play:
            kc = ip.card.fx.facts.get("keep_cost")
            if not kc or kc["when"] != when:
                continue
            need, use = kc.get("resources", 0), kc.get("use", 0)
            if self.resources >= need and ip.uses >= use:
                self.resources -= need
                ip.uses -= use
            else:
                gone.append(ip)
        for ip in gone:
            self._leave(ip)
        if gone:
            self._changed()

    def _tidy(self):
        """Discard cards that empty out: no uses left (Seal of the Seventh Sign)
        or no sealed tokens left (Shield of Faith)."""
        if not self._tidies:
            return
        gone = []
        for ip in self.play:
            fx = ip.card.fx
            spec = fx.facts.get("seal")
            if spec and spec.get("discard_empty") and not ip.sealed:
                gone.append((ip, "discard"))
            elif ip.card.uses and ip.uses <= 0 and fx.facts.get("empty"):
                gone.append((ip, fx.facts["empty"]))
        for ip, to in gone:
            self._leave(ip, to)
        if gone:
            self._changed()

    def _count(self, what: str, n: int = 1):
        self.turn_h[what] += n
        self.round_h[what] += n

    def _after_test(self, info: TestInfo):
        """Events played after a test passes or fails ("Look what I found!",
        Belly of the Beast)."""
        c, ab = self._hand_event("after_test", self.ctx(test=info),
                                 lambda c, a: not _has_lasting(a.do) or (self.in_turn and self.actions_left > 1))
        if c is not None:
            self._play_event(c, ab)

    def _play_event(self, c: SimCard, ab: Ability | None = None, ctx=None):
        self.hand.remove(c)
        self.resources -= c.cost
        self._count("cards_played")
        self.discard.append(c)
        self._after_play(c)
        ab = ab or c.event_ability
        if ab is not None:
            self.do(ab.do, ctx)
        if c.fx.handler is not None:
            self.handle(ab.when if ab is not None else "play", [c], ctx)

    # ----- the round ------------------------------------------------------------------

    def round_(self, r: int):
        self.round = r
        s, st = self.s, self.stats
        self.round_h = dict.fromkeys(HISTORY, 0)
        self.turn_h = dict.fromkeys(HISTORY, 0)
        if self.defeated:   # the game is over for this investigator
            self._record(r)
            return
        if r > 1 and s.treachery:   # mythos: one treachery test
            self.round_h["treacheries"] += 1
            ward, ab = self._hand_event("treachery")
            if ward:   # Ward of Protection: cancel it
                self._play_event(ward, ab)
                st.cancelled += 1
            else:
                st.treachery_tests += 1
                if self.test(s.treachery, None, self.skill_value(s.treachery, None), s.treachery_difficulty)[0]:
                    st.treachery_passes += 1
                else:
                    self.hurt(*s.treachery_hurt)
        if self.defeated:
            self._record(r)
            return
        for when in ("round_start", "turn_start"):   # refill uses, then "when your turn begins"
            if self._keeps:
                self._keep_costs(when)
            for ip in self.play:
                for ab in ip.card.fx.on(when):
                    ctx = self.ctx(ip)
                    if ab.ok(ctx) and self.can_pay(ab, ip):
                        self.pay(ab, ip)
                        self.do(ab.do, ctx)
            if self._handlers:
                self.handle(when, [ip for ip in self.play if ip.card.fx.handler is not None])
        self.probe(r)
        actions = 3 + sum(ip.card.fx.fact("extra_actions", 0) for ip in self.play)
        self.bonus_actions = 0
        self.end_turn = False
        self.in_turn = True
        self.handled = 0
        self.turn_h = dict.fromkeys(HISTORY, 0)
        for _ in range(30):   # a turn is never this long; this only guards against loops
            if actions <= 0:   # Quick Thinking and the like
                actions, self.bonus_actions = self.bonus_actions, 0
            if actions <= 0 or self.end_turn or self.defeated:
                break
            if self.pending:
                lost = min(self.pending, actions)
                self.pending -= lost
                actions -= lost
                st.actions["weakness"] += lost
                continue
            self.free_plays()
            self.actions_left = actions
            actions -= self.take_action(actions)
        self.in_turn = False
        self.actions_left = 0
        if self._keeps:
            self._keep_costs("turn_end")
        if self.lasting.items:
            self.lasting.expire("turn_end")
            self.lasting.expire("phase_end")
        self.free_plays()
        # enemy phase
        if not self.defeated and self._attacks():
            self.enemy_attack()
        # end of the round: Colt Vest Pocket and the like
        gone = [ip for ip in self.play if ip.discard_end]
        for ip in gone:
            self._leave(ip)
        if gone:
            self._changed()
        self.lasting.expire("round_end")
        self.lasting.expire("phase_end")
        for ip in list(self.play):   # Priest of Two Faiths: "at the end of the upkeep phase"
            for ab in ip.card.fx.on("round_end"):
                rctx = self.ctx(ip)
                if self.can_pay(ab, ip) and ab.ok(rctx):
                    self.pay(ab, ip)
                    self.do(ab.do, rctx)
        # upkeep
        for ip in self.play:
            ip.exhausted = False
            ip.free = ip.card.free
        self.draw(1)
        self.resources += 1
        limit = HAND_LIMIT + sum(ip.card.fx.fact("hand_size", 0) for ip in self.play)
        while len(self.hand) > limit:
            worst = min(self.hand, key=lambda c: (c.type == "asset", c.icons[ACTION_SKILL[s.action]]))
            self.hand.remove(worst)
            self.discard.append(worst)
        self._record(r)

    def _record(self, r: int):
        st = self.stats
        st.progress[r - 1].append(self.progress)
        st.damage[r - 1].append(self.damage)
        st.horror[r - 1].append(self.horror)

    def _attacks(self) -> bool:
        """Does an enemy attack in this enemy phase? With "engaged", the enemy
        you fight or evade attacks unless you defeated or evaded one this
        round; with "always", even while investigating."""
        mode = self.s.enemy_attacks
        if mode == "never" or (mode == "engaged" and self.s.action == "investigate"):
            return False
        return not (self.s.action in ("fight", "evade") and self.handled)

    def _hurting(self) -> str | None:
        """'damage' or 'horror' when the investigator is low enough on it to
        spend an action healing."""
        inv = self.s.inv
        if self.damage and self.health_left() <= max(2, inv.health // 3):
            return "damage"
        if self.horror and self.sanity_left() <= max(2, inv.sanity // 3):
            return "horror"
        return None

    @staticmethod
    def _heals(effects: list, kind: str) -> bool:
        s = _do_summary(effects)
        return bool(s.get("heal_either") or s.get(f"heal_{kind}"))

    def heal_with_ability(self, actions_left: int = 0) -> bool:
        """Use a healing ability on a card in play if the investigator is
        hurting: fast ones (Canteen) any time, others (First Aid) as an
        action when `actions_left` allows. Sets _healed_actions."""
        hurting = self._hurting()
        if not hurting:
            return False
        for ip in self.play:
            for ab in ip.card.fx.on("action"):
                if ab.get("use_for") != "heal":
                    continue
                cost = ab.cost.get("actions", 1)
                if not self._heals(ab.do, hurting) or cost > actions_left or not self.can_pay(ab, ip):
                    continue
                ctx = self.ctx(ip)
                if not ab.ok(ctx):
                    continue
                self.pay(ab, ip)
                self.do(ab.do, ctx)
                self._healed_actions = cost
                return True
        return False

    def _wanted_assets(self) -> list[SimCard]:
        out = [c for c in self.hand if c.type == "asset" and self._placeable(c) is not None
               and self._can_seal(c)]
        return sorted(out, key=lambda c: (-c.relevant(self.s.action), c.cost))

    def _useful_event(self, c: SimCard) -> bool:
        ab = c.event_ability
        if c.type != "event" or ab is None or ab.when != "play" or not ab.do or c.cost > self.resources:
            return False
        if c.boost_play is not None:   # weighed before a test instead (_boost)
            return False
        if c.bag_play:   # Keep Faith, Deep Knowledge: weigh what the bag change costs or gives
            return self._bag_event_worth(c, ab) >= 0.3 + 0.1 * c.cost
        if ab.cond is not None or not ab.plain:   # "play only as your first action", "1 per action this turn"
            ctx = self.ctx()
            if ab.cond is not None and not ab.cond(ctx):
                return False
            if any(e.name == "end_turn" for e in ab.do):   # Pay Day: only as the last action
                if not self.in_turn or self.actions_left > 1:
                    return False
            play = dict(_do_summary(ab.do))
            for name in ("resources", "draw", "clues", "damage"):
                if name not in play:
                    n = _amount(ab.do, name, ctx)
                    if n:
                        play[name] = n
            if play.get("draw", 0) < 2 and len(self.hand) > 1:   # Second Wind: a draw action's worth isn't enough
                play.pop("draw", None)
        else:
            play = _do_summary(ab.do)
        if play.get("clues") and self.s.action == "investigate" or play.get("damage") and self.s.action == "fight":
            return True
        if play.get("draw") and len(self.hand) <= 5:
            return True
        if play.get("actions"):
            return self.in_turn
        hurting = self._hurting()
        if hurting and self._heals(ab.do, hurting):
            return True
        if play.get("resources"):
            need = max((a.cost for a in self._wanted_assets()), default=0)
            return self.resources <= 3 or need > self.resources
        return False

    BAG_HORIZON = 3   # tests a bless or curse token is counted as affecting before it's drawn

    def _bag_value(self, effects: list, ctx) -> float:
        """What adding or removing bless and curse tokens is worth: the change
        in the chance of passing the spare action's test, over a few tests."""
        delta = {"bless": 0, "curse": 0}
        for e in effects:
            if e.cond is not None and not e.cond(ctx):
                continue
            if e.name in ("bless", "curse"):
                delta[e.name] += e.amount(ctx)
            elif e.name in ("remove_bless", "remove_curse"):
                delta[e.name[7:]] -= e.amount(ctx)
        if not delta["bless"] and not delta["curse"]:
            return 0.0
        s = self.s

        def p():
            m = max(self.methods(s.action), key=lambda m: m["value"])
            return self.chance(m["value"] - s.difficulty)

        p0 = p()
        saved = self.bless, self.curse
        self.bless = max(0, min(MAX_BLESS_CURSE, self.bless + delta["bless"]))
        self.curse = max(0, min(MAX_BLESS_CURSE, self.curse + delta["curse"]))
        self._bag_changed()
        try:
            p1 = p()
        finally:
            self.bless, self.curse = saved
            self._bag_changed()
        return self.BAG_HORIZON * (p1 - p0)

    def _bag_event_worth(self, c: SimCard, ab: Ability) -> float:
        ctx = self.ctx()
        if ab.cond is not None and not ab.cond(ctx):
            return -1.0
        worth = self._bag_value(ab.do, ctx)
        gains = {name: _amount(ab.do, name, ctx) for name in ("draw", "resources", "clues", "damage")}
        if gains["draw"] and len(self.hand) <= 5:
            worth += WEIGHTS["draw"] * gains["draw"]
        if gains["resources"] and (self.resources <= 3 or max((a.cost for a in self._wanted_assets()),
                                                               default=0) > self.resources):
            worth += WEIGHTS["resources"] * gains["resources"]
        if gains["clues"] and self.s.action == "investigate" or gains["damage"] and self.s.action == "fight":
            worth += gains["clues"] + gains["damage"]
        hurting = self._hurting()
        if hurting and self._heals(ab.do, hurting):
            worth += 1.0
        return worth

    def _can_seal(self, c: SimCard) -> bool:
        """An asset that's discarded with nothing sealed (Shield of Faith) waits
        until its tokens are in the bag."""
        spec = c.fx.facts.get("seal")
        if not spec or not spec.get("discard_empty"):
            return True
        allowed = spec["tokens"]
        if allowed == "any":
            return bool(self.bag)
        return ("bless" in allowed and self.bless > 0) or ("curse" in allowed and self.curse > 0) \
            or any(t[0] in allowed for t in self.bag)

    def _play_asset(self, c: SimCard):
        for ip in self._placeable(c) or []:
            self._leave(ip)
        self._changed()
        self.hand.remove(c)
        self.resources -= c.cost
        self._count("cards_played")
        self._enter(c)
        self._after_play(c)

    def free_plays(self):
        """Fast cards cost no action: play them whenever the policy would."""
        for _ in range(10):
            if self.heal_with_ability(0):
                continue
            c = next((c for c in self._wanted_assets() if c.fast and c.cost <= self.resources), None)
            if c:
                self._play_asset(c)
                continue
            c = next((c for c in self.hand if c.fast and self._useful_event(c)), None)
            if c:
                self._play_event(c)
                continue
            return

    def take_action(self, actions_left: int) -> int:
        """Take one action (or a multi-action ability). Returns actions used."""
        used = self._take_action(actions_left)
        self._count("actions", used - 1)   # the first was counted as it began
        return used

    def _take_action(self, actions_left: int) -> int:
        s, st = self.s, self.stats
        self._count("actions")   # "including this one"
        assets = self._wanted_assets()
        c = next((c for c in assets if c.cost <= self.resources), None)
        if c:
            self._play_asset(c)
            st.actions["play"] += 1
            return 1
        c = next((c for c in self.hand if self._useful_event(c)
                  and c.fx.fact("play_actions", 1) <= actions_left), None)
        if c:
            self._play_event(c)
            n = c.fx.fact("play_actions", 1)
            st.actions["play"] += n
            return n
        if self.heal_with_ability(actions_left):   # First Aid and the like
            st.actions["heal"] += self._healed_actions
            return self._healed_actions
        if len(self.hand) <= 1 and (self.deck or self.discard):
            self.draw(1)
            st.actions["draw"] += 1
            return 1
        if assets and min(a.cost for a in assets) - self.resources <= 2:
            for ip in self.play:   # Dario El-Amin and the like
                for ab in ip.card.fx.on("action"):
                    if ab.get("use_for") == "resources" and self.can_pay(ab, ip):
                        ctx = self.ctx(ip)
                        if not ab.ok(ctx):
                            continue
                        self.pay(ab, ip)
                        self.do(ab.do, ctx)
                        st.actions["resource"] += 1
                        return 1
            self.resources += 1
            st.actions["resource"] += 1
            return 1
        if self._boost(actions_left):   # Encyclopedia: an action spent on a lasting boost
            st.actions["boost"] += 1
            return 1
        m = self.best_method(s.action, s.difficulty, actions_left)
        cost = m["ability"].cost.get("actions", 1) if m["ability"] else 1
        if m.get("event"):
            ev = m["event"]
            self.hand.remove(ev)
            self.resources -= ev.cost
            self._after_play(ev)
        st.tests += 1
        st.actions["test"] += cost
        success, margin = self.test(m["skill"], s.action, m["value"], s.difficulty, m)
        st.passes += success
        if m.get("event"):
            rif = m["test"].get("return_if")
            back = rif is not None and rif(self.ctx(test=TestInfo(kind=s.action, passed=success, margin=margin)))
            (self.hand if back else self.discard).append(m["event"])
        return cost

    # ----- lasting boosts --------------------------------------------------------------

    def _lasting_of(self, ab: Ability, ctx) -> list:
        """The lasting effects an ability would start, as held items (not yet held)."""
        out = []
        for e in ab.do:
            if e.name == "lasting" and (e.cond is None or e.cond(ctx)):
                item = Lasting(e.value["do"], set(e.value["until"]), None, ctx)
                item.frozen = [(x, x.amount(ctx)) for x in item.effects]
                item.born = self.tests_started
                out.append(item)
        return out

    def _with(self, items: list, fn):
        """fn() with these lasting items held for a moment."""
        saved = self.lasting.items
        self.lasting.items = saved + items
        self.lasting.changed()
        try:
            return fn()
        finally:
            self.lasting.items = saved
            self.lasting.changed()

    def _boost(self, actions_left: int) -> bool:
        """Before a test action: play fast events (On the Beat, Mind over
        Matter, Will to Survive...) or use an action ability (Encyclopedia)
        whose lasting effect pays for itself over the tests left this turn.
        Plays every fast one that's worth it; returns True if an action was
        spent."""
        s = self.s
        if not self.in_turn:
            return False

        def p_now():
            m = self.best_method(s.action, s.difficulty, actions_left)
            return 1.0 if m["test"].get("auto") else self.chance(m["value"] - s.difficulty)

        def tests_boosted(items, k):
            return min(1, k) if all("next_test" in x.until for x in items) else k

        played = True
        while played:   # several fast boosts can stack
            played = False
            p0 = None
            for c in self.hand:
                ab = c.boost_play
                if ab is None or not c.fast or c.cost > self.resources:
                    continue
                ctx = self.ctx()
                if not ab.ok(ctx):
                    continue
                items = self._lasting_of(ab, ctx)
                if not items:
                    continue
                if p0 is None:
                    p0 = p_now()
                gain = tests_boosted(items, actions_left) * (self._with(items, p_now) - p0)
                gain += WEIGHTS["draw"] * _do_summary(ab.do).get("draw", 0)
                if gain >= 0.3 + 0.1 * c.cost:
                    self._play_event(c, ab, ctx)
                    played = True
                    break
        if actions_left < 2:
            return False
        p0 = None
        for ip in self.play:
            for ab in ip.card.boost_actions:
                if ab.cost.get("actions", 1) != 1 or not self.can_pay(ab, ip):
                    continue
                ctx = self.ctx(ip)
                if not ab.ok(ctx):
                    continue
                items = self._lasting_of(ab, ctx)
                if not items:
                    continue
                if p0 is None:
                    p0 = p_now()
                k = actions_left - 1
                n = tests_boosted(items, k)
                p1 = self._with(items, p_now)
                if n * p1 + (k - n) * p0 - actions_left * p0 > 0.05:
                    self.pay(ab, ip)
                    self.do(ab.do, ctx)
                    return True
        return False

    # ----- probing ------------------------------------------------------------------

    def probe(self, r: int):
        s, st = self.s, self.stats
        st.alive[r - 1] += 1
        st.hand[r - 1].append(len(self.hand))
        st.resources[r - 1].append(self.resources)
        if len(self.hand) <= 1:
            st.low_hand += 1
        if any(c.type == "asset" and c.cost > self.resources and self._placeable(c) is not None for c in self.hand):
            st.stuck += 1
        rescue = 0
        for c in self.hand:
            ab = c.event_ability
            if ab is not None and ab.when == "would_fail" and c.cost <= self.resources:
                rescue = max(rescue, _amount(ab.do, "rescue", self.ctx()))
        for key in s.challenges:
            _, action, skill = CHALLENGES[key]
            src = None
            if action:
                m = max(self.methods(action), key=lambda m: m["value"])
                value, skill = m["value"], m["skill"]
                src = m.get("source") or m.get("event")
            else:
                value = self.skill_value(skill, None)
            row = st.probe[key]
            prepared = (self._commit_candidates(skill, action, src), self._pumps(skill, action, src)) \
                if s.goal is not None else None
            for d in DIFFICULTIES:
                v, _, _, _ = self.plan(skill, action, value, d, prepared)
                p = self.chance(v + (rescue if s.goal is not None else 0) - d)
                row[d] += p
                if d == s.difficulty:
                    st.probe_round[key][r - 1] += p
            if s.difficulty not in DIFFICULTIES:
                v, _, _, _ = self.plan(skill, action, value, s.difficulty, prepared)
                st.probe_round[key][r - 1] += self.chance(v - s.difficulty)

    def finish(self):
        st = self.stats
        st.defeats.append(self.defeats)
        if self.defeated:
            st.defeated.append(self.defeated)
        st.reshuffles += self.reshuffled
        for name, r in self.first_asset.items():
            st.assets.setdefault(name, []).append(r)
        for name, r in self.first_weakness.items():
            st.weaknesses.setdefault(name, []).append(r)


# ----- settings, entry point, report -------------------------------------------------


def settings() -> list[SimSetting]:
    bags = load_bags()
    tests = [(k, v[0]) for k, v in CHALLENGES.items()]
    return [
        SimSetting("action", "Spend spare actions on", "select", "investigate",
                   [("investigate", "Investigating"), ("fight", "Fighting"), ("evade", "Evading")],
                   help="After playing cards, drawing and gaining resources as needed"),
        SimSetting("difficulty", "Shroud / enemy fight / evade", "number", 3, min=1, max=8),
        SimSetting("treachery", "Treachery test each round", "select", "willpower",
                   [("none", "None"), ("willpower", "Willpower"), ("agility", "Agility"),
                    ("combat", "Combat"), ("intellect", "Intellect")]),
        SimSetting("treachery_difficulty", "Treachery difficulty", "number", 3, min=1, max=8),
        SimSetting("bag", "Chaos bag", "select", bags[1]["key"] if len(bags) > 1 else bags[0]["key"],
                   [(b["key"], b["label"]) for b in bags] + [("custom", "Type my own")]),
        SimSetting("custom_bag", "Tokens", "text", "",
                   help="e.g. +1 0 0 -1 -1 -2 -3 skull cultist auto_fail elder_sign", show_if=("bag", "custom")),
        SimSetting("symbols", "Skull, cultist, tablet and elder thing count as", "number", -2, min=-8, max=2),
        SimSetting("commit", "Commit cards", "select", "p75",
                   list(COMMIT_LABELS.items())),
        SimSetting("mulligan", "Mulligan the opening hand", "toggle", True),
        SimSetting("enemy_health", "Enemy health", "number", 3, min=1, max=10,
                   help="Damage to defeat an enemy, when fighting"),
        SimSetting("weakness_actions", "Actions lost per weakness drawn", "number", 1, min=0, max=3),
        SimSetting("enemy_attacks", "Enemy attacks", "select", "engaged",
                   [("engaged", "When fighting or evading, unless you defeated or evaded one that round"),
                    ("always", "Every round, unless you defeated or evaded one that round"),
                    ("never", "Never")],
                   help="One attack in each enemy phase"),
        SimSetting("enemy_damage", "Enemy attack: damage", "number", 1, min=0, max=5),
        SimSetting("enemy_horror", "Enemy attack: horror", "number", 0, min=0, max=5),
        SimSetting("treachery_damage", "Failed treachery: damage", "number", 0, min=0, max=5),
        SimSetting("treachery_horror", "Failed treachery: horror", "number", 0, min=0, max=5),
        SimSetting("challenges", "Show the chance to pass", "multiselect",
                   ["investigate", "fight", "evade", "willpower", "agility"], tests),
        SimSetting("rounds", "Rounds per game", "number", 10, min=1, max=25),
        SimSetting("runs", "Games to play", "number", 1000, min=100, max=5000, step=100),
        SimSetting("seed", "Random seed", "text", "", help="Same seed, same results; leave empty for new ones"),
    ]


def build_setup(deck: Deck, pool: Pool, values: dict, effects: dict) -> tuple[Setup, list[str]]:
    problems = []
    identity = pool.get(deck.identity)
    inv = investigator(identity)
    cards = []
    for card_id, qty in deck.slots.items():
        card = pool.get(card_id)
        if card is None or card.get("kind") == "investigator":
            continue
        sc = apply_icons_from(sim_card(card, effects), inv)
        cards += [sc] * qty
    if values["bag"] == "custom":
        tokens, problems = parse_tokens(values["custom_bag"])
        label = "your bag"
    else:
        bag = next(b for b in load_bags() if b["key"] == values["bag"])
        tokens, problems = parse_tokens(bag["tokens"])
        label = bag["label"]
    if not tokens:
        problems.append("The chaos bag is empty; using the standard Night of the Zealot bag")
        tokens, _ = parse_tokens(load_bags()[1]["tokens"])
        label = load_bags()[1]["label"]
    bag = []
    for t in tokens:
        if isinstance(t, int):
            bag.append((str(t), t, False))
        elif t == "auto_fail":
            bag.append((t, 0, True))
        elif t == "elder_sign":
            bag.append((t, inv.elder, False))
        elif t in ("bless", "curse"):
            bag.append(BLESS if t == "bless" else CURSE)
        else:
            bag.append((t, int(values["symbols"]), False))
    setup = Setup(
        inv=inv, cards=cards, action=values["action"], difficulty=int(values["difficulty"]),
        treachery=None if values["treachery"] == "none" else values["treachery"],
        treachery_difficulty=int(values["treachery_difficulty"]), goal=COMMIT_GOAL[values["commit"]],
        mulligan=values["mulligan"], enemy_health=int(values["enemy_health"]),
        weakness_actions=int(values["weakness_actions"]), rounds=int(values["rounds"]),
        challenges=values["challenges"] or ["investigate"], bag=bag,
        enemy_attacks=values.get("enemy_attacks", "never"),
        attack=(int(values.get("enemy_damage", 1)), int(values.get("enemy_horror", 1))),
        treachery_hurt=(int(values.get("treachery_damage", 0)), int(values.get("treachery_horror", 0))),
    )
    setup.bag_label = label
    return setup, problems


def run(deck: Deck, pool: Pool, values: dict) -> SimReport:
    started = time.perf_counter()
    effects, warnings = load_effects()
    setup, problems = build_setup(deck, pool, values, effects)
    runs = int(values["runs"])
    seed = values.get("seed", "").strip()
    rng = random.Random(int(seed) if seed.lstrip("-").isdigit() else (seed or None))
    stats = Stats(setup, runs)
    for _ in range(runs):
        game = Run(setup, rng, stats)
        game.opening()
        for r in range(1, setup.rounds + 1):
            game.round_(r)
        game.finish()
    report = build_report(setup, stats, values)
    report.warnings = problems + warnings
    report.seconds = time.perf_counter() - started
    return report


def _avg(samples: list) -> float:
    return sum(samples) / len(samples) if samples else 0.0


def _checkpoints(rounds: int) -> list[int]:
    return sorted({r for r in (1, 3, 5, rounds) if r <= rounds})


def build_report(setup: Setup, st: Stats, values: dict) -> SimReport:
    runs, R = st.runs, setup.rounds
    turns = max(1, sum(st.alive))   # turns actually played (defeated investigators stop)
    alive = [max(1, n) for n in st.alive]
    rounds = [str(r) for r in range(1, R + 1)]
    checks = _checkpoints(R)
    unit_one, unit_many = UNIT[setup.action]
    action_label = {"investigate": "investigating", "fight": "fighting", "evade": "evading"}[setup.action]
    sections = []

    # Chance to pass
    grid = SimTable(
        ["Test"] + [str(d) for d in DIFFICULTIES],
        [[Cell(CHALLENGES[k][0])] + [pct(st.probe[k][d] / turns) for d in DIFFICULTIES] for k in setup.challenges],
        caption="Columns are the difficulty: shroud, enemy fight or evade value, or the treachery's test.")
    by_round = SimTable(
        ["Test"] + [f"Round {r}" for r in checks],
        [[Cell(CHALLENGES[k][0])] + [pct(st.probe_round[k][r - 1] / alive[r - 1]) for r in checks]
         for k in setup.challenges],
        caption=f"At difficulty {setup.difficulty}, as the game goes on and assets come into play.")
    sections.append(SimSection(
        "Chance to pass", [grid, by_round],
        intro="The chance of passing each kind of test at the start of a turn, using the cards in play, "
              "what the commit policy would commit from the hand, and the chaos bag. Averaged over every "
              "turn of every game."))

    # Main action
    finals = sorted(st.progress[-1]) if st.progress[-1] else [0]
    items = [
        (f"{unit_many.capitalize()} per game", f"{sum(finals) / len(finals):.1f}",
         f"Average over {runs:,} games of {R} rounds; the middle 80% got "
         f"{finals[len(finals) // 10]}–{finals[min(len(finals) - 1, len(finals) * 9 // 10)]}"),
        ("Tests passed", f"{st.passes / st.tests * 100:.0f}%" if st.tests else "–",
         f"{st.tests / runs:.1f} {action_label} tests per game"),
    ]
    if setup.action == "fight":
        items.append(("Enemies defeated", f"{sum(st.defeats) / runs:.1f}",
                      f"Per game, at {setup.enemy_health} health each"))
    if setup.treachery:
        items.append((f"{setup.treachery.capitalize()} treacheries passed",
                      f"{st.treachery_passes / st.treachery_tests * 100:.0f}%" if st.treachery_tests else "–",
                      f"One test at difficulty {setup.treachery_difficulty} each round from round 2"))
    sections.append(SimSection(
        f"Spare actions: {action_label}", [
            SimStats(items),
            SimChart(f"{unit_many.capitalize()} so far", rounds, [band(unit_many.capitalize(), st.progress)],
                     y_label=unit_many, caption="Middle line: the typical game. Band: the middle 80% of games."),
        ],
        intro=f"Each spare action goes to {action_label} at difficulty {setup.difficulty}, using the best "
              f"card for it."))

    # Hand
    sections.append(SimSection("Hand", [
        SimStats([
            ("Turns starting with 0–1 cards", f"{st.low_hand / turns * 100:.0f}%", None),
            ("Tests with nothing to commit", f"{st.short / max(1, st.tests + st.treachery_tests) * 100:.0f}%",
             "Tests the policy wanted to commit to, where the hand had no card worth committing"),
            ("Games that drew the whole deck", f"{st.reshuffles / runs * 100:.0f}%",
             "Reshuffling the discard pile costs 1 horror in the real game"),
        ]),
        SimChart("Cards in hand at the start of each turn", rounds, [band("Hand", st.hand)], y_label="cards",
                 caption="Middle line: the typical game. Band: the middle 80% of games."),
    ]))

    # Resources and actions
    names = [("play", "Playing cards"), ("draw", "Drawing"), ("resource", "Gaining resources"),
             ("heal", "Healing"), ("test", f"Tests ({action_label})"), ("weakness", "Lost to weaknesses")]
    if st.actions["boost"]:
        names.insert(4, ("boost", "Lasting boosts (Encyclopedia...)"))
    sections.append(SimSection("Resources and actions", [
        SimStats([("Turns with an asset you can't afford", f"{st.stuck / turns * 100:.0f}%", None)]),
        SimChart("Resources at the start of each turn", rounds, [band("Resources", st.resources)],
                 y_label="resources"),
        SimTable(["Action", "Per turn", "Share"],
                 [[Cell(label), Cell(f"{st.actions[k] / turns:.2f}"),
                   pct(st.actions[k] / max(1, sum(st.actions.values())))] for k, label in names],
                 caption="Where the investigation phase's actions go."),
    ]))

    # Damage and horror
    inv = setup.inv
    defeated = sorted(st.defeated)
    hurt_items = [
        ("Games where the investigator was defeated", f"{len(defeated) / runs * 100:.0f}%",
         f"Typically in round {defeated[len(defeated) // 2]}" if defeated
         else f"{inv.health} health, {inv.sanity} sanity"),
        ("Damage and horror on you at the end", f"{_avg(st.damage[-1]):.1f} / {_avg(st.horror[-1]):.1f}",
         f"Average, of {inv.health} health and {inv.sanity} sanity"),
        ("Soaked by assets", f"{st.soaked / runs:.1f}", "Damage and horror per game"),
        ("Healed", f"{st.healed / runs:.1f}", "Per game"),
    ]
    if st.cancelled:
        hurt_items.append(("Cancelled", f"{st.cancelled / runs:.1f}",
                           "Damage, horror, attacks and treacheries per game"))
    hurt_blocks = [SimStats(hurt_items), SimChart(
        "Damage and horror on you", rounds, [band("Damage", st.damage), band("Horror", st.horror)],
        y_label="tokens", caption="At the end of each round. Middle line: the typical game. Band: the middle 80%.")]
    if defeated:
        hurt_blocks.append(SimTable(
            ["", *[f"By round {r}" for r in checks]],
            [[Cell("Defeated")] + [pct(sum(1 for x in defeated if x <= r) / runs) for r in checks]],
            caption="A defeated investigator stops playing; later rounds count what they had by then."))
    if st.lost_assets:
        hurt_blocks.append(SimTable(
            ["Asset", "Defeated per game"],
            [[Cell(name), Cell(f"{n / runs:.2f}")] for name, n in st.lost_assets.most_common(10)],
            caption="Assets that soaked enough damage or horror to be discarded."))
    def amount(dh: tuple) -> str:
        return " and ".join(f"{n} {kind}" for n, kind in zip(dh, ("damage", "horror")) if n) or "nothing"

    sources = []
    if setup.enemy_attacks != "never":
        sources.append(f"an enemy attack ({amount(setup.attack)}) in each enemy phase "
                       + ("while fighting or evading" if setup.enemy_attacks == "engaged" else "")
                       + " unless you defeated or evaded an enemy that round")
    if setup.treachery and any(setup.treachery_hurt):
        sources.append(f"{amount(setup.treachery_hurt)} for each failed treachery test")
    sources.append("1 horror for reshuffling your deck, and what your cards cost")
    sections.append(SimSection("Damage and horror", hurt_blocks,
                               intro="Sources: " + "; ".join(s.replace("  ", " ") for s in sources) + ". "
                                     "Damage goes on assets with health (horror on sanity) while they survive it, "
                                     "and on them anyway when you are down to 2."))

    # Assets
    if st.assets:
        def by_round(samples: list, r: int) -> float:
            return sum(1 for x in samples if x <= r) / runs
        rows = sorted(st.assets.items(), key=lambda kv: -by_round(kv[1], checks[min(1, len(checks) - 1)]))
        sections.append(SimSection("Assets in play", [SimTable(
            ["Asset"] + [f"By round {r}" for r in checks],
            [[Cell(name)] + [pct(by_round(samples, r)) for r in checks] for name, samples in rows[:20]],
            caption="Share of games where at least one copy had been played by then (round 1 includes cards put into play from the opening hand).")]))

    # Weaknesses
    weak_names = sorted({c.name for c in setup.cards if c.type == "weakness"})
    if weak_names:
        rows = []
        for name in weak_names:
            samples = st.weaknesses.get(name, [])
            typical = sorted(samples)[len(samples) // 2] if samples else None
            rows.append([Cell(name)] + [pct(sum(1 for x in samples if x <= r) / runs) for r in checks]
                        + [Cell(str(typical) if typical is not None else "–")])
        sections.append(SimSection("Weaknesses", [SimTable(
            ["Weakness"] + [f"Drawn by round {r}" for r in checks] + ["Typical round"], rows,
            caption=f"Each one costs {setup.weakness_actions} action{'s' if setup.weakness_actions != 1 else ''} "
                    f"when drawn (change this above); their own effects aren't simulated.")]))

    # Coverage
    distinct = {c.id: c for c in setup.cards if c.type not in ("weakness",)}
    partial = sorted(c.name for c in distinct.values() if not c.modelled)
    notes = sorted({f"{c.name}: {c.fx.note}" for c in distinct.values() if c.fx.note})
    lines = [f"{len(distinct) - len(partial)} of the deck's {len(distinct)} different cards are fully modelled."]
    if partial:
        lines.append("Counted only for their icons, cost and slots: " + ", ".join(partial) + ".")
    lines += notes
    lines += [
        f"{setup.inv.name}: skills {', '.join(f'{setup.inv.skills[s]} {s}' for s in SKILLS)}; elder sign "
        f"+{setup.inv.elder}. Investigator abilities aren't simulated.",
        "Not simulated: movement, enemies other than the one you fight or evade, other encounter cards, "
        "other players.",
        "The simulated player follows fixed rules, so these figures are best for comparing versions of a deck "
        "rather than predicting a real game.",
    ]
    sections.append(SimSection("How this deck was modelled", [SimNotes(lines)]))

    summary = (f"{runs:,} games of {R} rounds · {setup.inv.name} · {setup.bag_label} "
               f"(symbols {int(values['symbols']):+d}) · commit: {COMMIT_LABELS[values['commit']].lower()}")
    return SimReport(sections, summary=summary)
