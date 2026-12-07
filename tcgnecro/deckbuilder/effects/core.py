"""The card effects engine's game-agnostic core.

A card's effects entry is data:

    {"name": "Flashlight", "counters": {"uses": 3},
     "abilities": [{"when": "action", "cost": {"use": 1},
                    "test": {"action": "investigate", "bonus": 2}}]}

Card-level facts (`counters`, `slots`, ...) sit beside `abilities`, a list
of triggered abilities. Every ability has the same parts:

    when    the trigger, a name the game defines ("play", "after_test"...)
    if      optional condition, an expression (expr.py)
    cost    what is paid, {kind: value} with kinds the game defines
    do      effects in order: [{effect: value, "if"?: ..., "as"?: ..., "target"?: ...}]
    limit   optional: "round", "test", or {"per": ..., "max": N}
    target  optional: what the effects act on ("enemy", "trigger.card"...), chosen by the game

plus any extra fields the game allows (`test`, `success`, ...). An entry can
also name a `handler`: a Python function the game registered, for the odd card
that data can't express.

Each game describes its words in a `Vocabulary`: triggers (and the names
their context adds), state names and functions for expressions, cost kinds,
effects, facts and extra ability fields, each with a checker. `compile_entry`
checks an entry against it and compiles it (expressions to closures, abilities
indexed by trigger); `run` carries out a `do` list against the game.

The core decides nothing about play. The game fires triggers at the right
moments, picks which abilities to use (its policy), and applies effects;
the core supplies conditions, amounts, bound results, per-effect conditions,
targets and lasting effects so every game gets them the same way.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from tcgnecro.deckbuilder.effects.expr import Context, Expr, ExprError, compile_expr

Checker = Callable[[Any, "Compiler"], list]   # (value, compiler) -> problems


# ----- vocabulary ---------------------------------------------------------------------


@dataclass
class Vocabulary:
    """What one game's effects can say. Checkers take (value, compiler) and
    return a list of problems (empty: fine); `compiler.amount(...)` and
    `compiler.effects(...)` help check nested parts."""

    game: str
    triggers: dict[str, set] = field(default_factory=dict)      # trigger -> extra context names
    names: set = field(default_factory=set)                     # game-state names
    functions: dict[str, Callable] = field(default_factory=dict)
    costs: dict[str, Checker] = field(default_factory=dict)
    effects: dict[str, Checker] = field(default_factory=dict)
    facts: dict[str, Checker] = field(default_factory=dict)
    fields: dict[str, Checker] = field(default_factory=dict)    # extra ability keys
    fact_names: set = field(default_factory=set)                # extra names expressions in facts can read
    attrs: dict = field(default_factory=dict)                   # name -> its attributes (checked in expressions)
    handlers: dict[str, Callable] = field(default_factory=dict)

    def handler(self, name: str):
        """Decorator: register a Python function as a named handler."""
        def register(fn):
            self.handlers[name] = fn
            return fn
        return register


ENTRY_KEYS = {"name", "note", "abilities", "handler"}
ABILITY_KEYS = {"when", "if", "cost", "do", "limit", "target"}
EFFECT_OPTIONS = {"if", "as", "target"}
# Names every ability's expressions can read, whatever the trigger.
COMMON_NAMES = {"self", "target"}


# ----- compiled forms ---------------------------------------------------------------


@dataclass(eq=False)
class Effect:
    name: str
    value: Any                 # plain data, with Expr where an amount was an expression
    cond: Expr | None = None
    bind: str | None = None    # "as": the result's name for later effects
    target: Any = None         # target spec, resolved by the game
    dynamic: bool = False      # value holds an Expr somewhere

    def amount(self, ctx) -> Any:
        return resolve(self.value, ctx) if self.dynamic else self.value


@dataclass(eq=False)
class Ability:
    index: int
    when: str
    cond: Expr | None
    cost: dict
    do: list
    limit: Any = None
    fields: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)
    target: Any = None         # target spec for the whole ability, resolved by the game
    plain: bool = False        # no condition anywhere and no expressions: needs no context

    def __post_init__(self):
        self.plain = self.cond is None and self.target is None and all(
            e.cond is None and not e.dynamic and e.target is None for e in self.do)

    def get(self, key: str, default=None):
        return self.fields.get(key, default)

    def ok(self, ctx) -> bool:
        return self.cond is None or bool(self.cond(ctx))


@dataclass(eq=False)
class Entry:
    code: str
    name: str = ""
    note: str = ""
    facts: dict = field(default_factory=dict)
    abilities: list = field(default_factory=list)
    handler: Callable | None = None
    by_when: dict = field(default_factory=dict)
    raw: dict = field(default_factory=dict)
    present: bool = True       # False only for EMPTY: the card has no entry

    def on(self, when: str) -> list:
        return self.by_when.get(when, NONE)

    def fact(self, key: str, default=None):
        return self.facts.get(key, default)

    def __bool__(self):
        return self.present


NONE: tuple = ()
EMPTY = Entry(code="", present=False)   # a card with no effects entry


def resolve(value, ctx):
    """Evaluate the expressions inside a value (dicts and lists too)."""
    if isinstance(value, Expr):
        return value(ctx)
    if isinstance(value, dict):
        return {k: resolve(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, ctx) for v in value]
    return value


def _has_expr(value) -> bool:
    if isinstance(value, Expr):
        return not value.constant
    if isinstance(value, dict):
        return any(_has_expr(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_expr(v) for v in value)
    return False


# ----- checking and compiling ----------------------------------------------------------


class Compiler:
    """Checks and compiles entries against a vocabulary. Problems collect in
    `problems`; checkers use `amount`, `expr` and `effects` for nested parts."""

    def __init__(self, vocab: Vocabulary):
        self.vocab = vocab
        self.problems: list[str] = []
        self.where = ""
        self._names = vocab.names | COMMON_NAMES
        self._bound: set = set()

    # helpers for checkers --------------------------------------------------------

    def expr(self, source, what: str = "") -> Expr | None:
        try:
            return compile_expr(source, self.vocab.functions, self._names | self._bound, self.vocab.attrs)
        except ExprError as e:
            self.problems.append(f"{self.where}{what}: {e}")
            return None

    def amount(self, value, what: str = "", whole: bool = True) -> Any:
        """A number, or an expression string compiled to Expr."""
        if isinstance(value, bool):
            self.problems.append(f"{self.where}{what} should be a number")
            return value
        if isinstance(value, (int, float)):
            if whole and not isinstance(value, int):
                self.problems.append(f"{self.where}{what} should be a whole number")
            return value
        if isinstance(value, str):
            return self.expr(value, what)
        self.problems.append(f"{self.where}{what} should be a number or an expression")
        return value

    def effects(self, items, what: str = "do") -> list:
        """Check and compile a `do` list."""
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list):
            self.problems.append(f"{self.where}{what} should be a list of effects")
            return []
        out = []
        for i, item in enumerate(items):
            here = f"{what}[{i + 1}]"
            if not isinstance(item, dict):
                self.problems.append(f"{self.where}{here} should be an object")
                continue
            names = [k for k in item if k not in EFFECT_OPTIONS]
            if len(names) != 1:
                self.problems.append(f"{self.where}{here} should have exactly one effect, has "
                                     f"{', '.join(names) or 'none'}")
                continue
            name = names[0]
            check = self.vocab.effects.get(name)
            if check is None:
                hint = self._suggest(name, self.vocab.effects)
                self.problems.append(f"{self.where}{here}: unknown effect '{name}'{hint}")
                continue
            cond = self.expr(item["if"], f"{here}.if") if "if" in item else None
            before = len(self.problems)
            value = self._compile_value(item[name], check, f"{here}.{name}")
            if len(self.problems) > before:
                continue
            e = Effect(name, value, cond, item.get("as"), item.get("target"), _has_expr(value))
            if e.bind:
                self._bound.add(e.bind)
            out.append(e)
        return out

    def _compile_value(self, value, check: Checker, what: str):
        saved = self.where
        self.where = f"{saved}{what}"
        try:
            result = check(value, self)
        finally:
            self.where = saved
        # A checker returns problems (list) or (problems, compiled value).
        if isinstance(result, tuple):
            problems, compiled = result
        else:
            problems, compiled = result, value
        self.problems += [f"{self.where}{what}: {p}" for p in problems]
        return compiled

    @staticmethod
    def _suggest(name: str, known) -> str:
        import difflib
        close = difflib.get_close_matches(name, list(known), n=1)
        return f" (did you mean '{close[0]}'?)" if close else ""

    # entries -----------------------------------------------------------------

    def entry(self, code: str, raw) -> Entry | None:
        """The compiled entry, or None with problems recorded."""
        start = len(self.problems)
        name = raw.get("name", "?") if isinstance(raw, dict) else "?"
        self.where = f"{code} ({name}) "
        if not isinstance(raw, dict):
            self.problems.append(f"{code}: should be an object")
            return None
        e = Entry(code=code, name=raw.get("name", ""), note=raw.get("note", ""), raw=raw)
        self._names = self.vocab.names | COMMON_NAMES | self.vocab.fact_names
        for key, value in raw.items():
            if key in ENTRY_KEYS:
                continue
            check = self.vocab.facts.get(key)
            if check is None:
                self.problems.append(f"{self.where}unknown key '{key}'{self._suggest(key, self.vocab.facts)}")
                continue
            e.facts[key] = self._compile_value(value, check, key)
        self._names = self.vocab.names | COMMON_NAMES
        if "handler" in raw:
            fn = self.vocab.handlers.get(raw["handler"])
            if fn is None:
                self.problems.append(f"{self.where}unknown handler '{raw['handler']}'")
            e.handler = fn
        abilities = raw.get("abilities", [])
        if not isinstance(abilities, list):
            self.problems.append(f"{self.where}abilities should be a list")
            abilities = []
        for i, a in enumerate(abilities):
            ab = self.ability(i, a)
            if ab is not None:
                e.abilities.append(ab)
                e.by_when.setdefault(ab.when, []).append(ab)
        self.where = ""
        return e if len(self.problems) == start else None

    def ability(self, i: int, a) -> Ability | None:
        saved = self.where
        self.where = f"{saved}ability {i + 1}"
        self._bound = set()
        try:
            if not isinstance(a, dict):
                self.problems.append(f"{self.where} should be an object")
                return None
            when = a.get("when")
            if when not in self.vocab.triggers:
                self.problems.append(f"{self.where}: unknown trigger {when!r}"
                                     f"{self._suggest(str(when), self.vocab.triggers)}")
                return None
            context = self.vocab.triggers[when]
            self._names = self.vocab.names | COMMON_NAMES | set(context)
            for key in a:
                if key not in ABILITY_KEYS and key not in self.vocab.fields:
                    self.problems.append(f"{self.where}: unknown key '{key}'"
                                         f"{self._suggest(key, ABILITY_KEYS | set(self.vocab.fields))}")
            cond = self.expr(a["if"], ".if") if "if" in a else None
            cost = {}
            raw_cost = a.get("cost", {})
            if not isinstance(raw_cost, dict):
                self.problems.append(f"{self.where}.cost should be an object")
                raw_cost = {}
            for kind, value in raw_cost.items():
                check = self.vocab.costs.get(kind)
                if check is None:
                    hint = self._suggest(kind, self.vocab.costs)
                    self.problems.append(f"{self.where}.cost: unknown cost '{kind}'{hint}")
                    continue
                cost[kind] = self._compile_value(value, check, f".cost.{kind}")
            fields = {}
            for key, check in self.vocab.fields.items():
                if key in a:
                    fields[key] = self._compile_value(a[key], check, f".{key}")
            do = self.effects(a.get("do", []), ".do")
            limit = a.get("limit")
            if limit is not None and not (limit in ("round", "test", "turn", "phase") or (
                    isinstance(limit, dict) and set(limit) <= {"per", "max"} and isinstance(limit.get("max", 1), int))):
                self.problems.append(f"{self.where}.limit should be round, test, turn, phase or "
                                     "{\"per\": ..., \"max\": N}")
            return Ability(i, when, cond, cost, do, limit, fields, a, a.get("target"))
        finally:
            self.where = saved
            self._names = self.vocab.names | COMMON_NAMES


def compile_entry(vocab: Vocabulary, code: str, raw) -> tuple[Entry | None, list[str]]:
    c = Compiler(vocab)
    e = c.entry(code, raw)
    return e, c.problems


def compile_table(vocab: Vocabulary, table: dict) -> tuple[dict[str, Entry], list[str]]:
    """Compile every entry; ones with problems are left out and reported."""
    out, problems = {}, []
    for code, raw in table.items():
        if code.startswith("_"):
            continue
        e, bad = compile_entry(vocab, code, raw)
        if bad:
            problems += bad
        else:
            out[code] = e
    return out, problems


# ----- running effects -----------------------------------------------------------------


@dataclass(eq=False)
class Lasting:
    """An effect that holds until one of `until` happens."""

    effects: list
    until: set
    source: Any = None
    ctx: Any = None


class LastingEffects:
    """The lasting effects currently held. The game asks `active()` where they
    apply and calls `expire(event)` when something in their `until` happens."""

    def __init__(self):
        self.items: list[Lasting] = []

    def add(self, item: Lasting):
        self.items.append(item)

    def expire(self, event: str) -> list[Lasting]:
        gone = [x for x in self.items if event in x.until]
        if gone:
            self.items = [x for x in self.items if event not in x.until]
        return gone

    def active(self) -> list[Lasting]:
        return self.items

    def __bool__(self):
        return bool(self.items)


class Game:
    """What `run` needs from a game. Subclass or duck-type it."""

    lasting: LastingEffects | None = None

    def apply(self, effect: Effect, value, ctx) -> Any:   # pragma: no cover - interface
        raise NotImplementedError

    def choose_target(self, spec, ctx):
        return spec


MAX_DEPTH = 8


def run(effects: list, ctx: Context, game, source=None, depth: int = 0) -> Context:
    """Carry out a `do` list in order: skip effects whose `if` fails, resolve
    targets and amounts, hold `lasting` effects, and bind results named with
    `as` for the effects after them. Returns the context (with bindings)."""
    if depth > MAX_DEPTH:
        return ctx
    for e in effects:
        if e.cond is not None and not e.cond(ctx):
            continue
        if e.target is not None:
            ctx["target"] = game.choose_target(e.target, ctx)
        if e.name == "lasting" and getattr(game, "lasting", None) is not None:
            spec = e.value
            until = spec.get("until", [])
            game.lasting.add(Lasting(spec.get("do", []), set(until if isinstance(until, list) else [until]),
                                     source, ctx))
            continue
        result = game.apply(e, e.amount(ctx), ctx)
        if e.bind:
            ctx[e.bind] = result
    return ctx


def use(ability: Ability, ctx: Context, game, source=None) -> Context:
    """Run an ability's effects: resolve its target (into ctx `target`), then
    `run` its `do` list. Paying the cost is the game's part."""
    if ability.target is not None:
        ctx["target"] = game.choose_target(ability.target, ctx)
    return run(ability.do, ctx, game, source)


def summary(effects: list, keys=None) -> dict:
    """Plain numbers per effect name, for a policy that wants to know what a
    `do` list gives without running it (expressions and conditional effects
    are left out; dict values are summed per key as name_key)."""
    out: dict = {}
    for e in effects:
        if e.cond is not None or e.dynamic or (keys is not None and e.name not in keys):
            continue
        v = e.value
        if isinstance(v, bool):
            out[e.name] = out.get(e.name, False) or v
        elif isinstance(v, (int, float)):
            out[e.name] = out.get(e.name, 0) + v
        elif isinstance(v, dict):
            for k, n in v.items():
                if isinstance(n, (int, float)) and not isinstance(n, bool):
                    out[f"{e.name}_{k}"] = out.get(f"{e.name}_{k}", 0) + n
    return out
