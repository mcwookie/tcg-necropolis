"""Expressions in card effects: conditions (`if`) and amounts.

Same tokens and operators as the deck builder's Query box (BuildQL), so
anyone who writes queries can read them:

    test.kind == 'investigate' & test.margin >= 2
    test.skill ?? ['intellect', 'agility']
    min(15, damage) * 2
    not exhausted | hand >= 3

Operators, loosest first: `|`, `&`, `not`, comparisons (`==` `!=` `<` `<=`
`>` `>=` `??` any-of `!??` none-of), `+ -`, `* / %`, unary `-`. Values are
numbers, 'strings' or "strings", true / false / null, [lists], dotted names
(`test.margin`) and function calls (`min(a, b)`). A name on the left of `??`
may hold a list or set: it matches if any of its values is in the right-hand
list.

Expressions compile once, at load, into Python closures (no eval). Names are
checked then too: each game says which names and functions exist
(`Vocabulary`), and an unknown one is a load error. At run time a closure
takes a context: anything with `get(name)` that returns a value for a
top-level name (see `Context`).
"""

from __future__ import annotations

import operator
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from tcgnecro.deckbuilder.buildql import QueryError, Token, tokenize


class ExprError(ValueError):
    pass


# Functions every game has. Each takes the context first.
def _pick(ctx, cond, a, b):
    return a if cond else b


def _count(ctx, items):
    return len(items or ())


BUILTINS: dict[str, Callable] = {
    "min": lambda ctx, *a: min(a),
    "max": lambda ctx, *a: max(a),
    "pick": _pick,
    "count": _count,
    "abs": lambda ctx, a: abs(a),
}
CONSTANTS = {"true": True, "false": False, "null": None}


class Context:
    """What expressions read: `vars` first (the trigger's details, bound
    results), then `lookup(name)` for game state."""

    __slots__ = ("lookup", "vars")

    def __init__(self, lookup: Callable[[str], Any] | None = None, **vars):
        self.vars = vars
        self.lookup = lookup

    def get(self, name: str):
        if name in self.vars:
            return self.vars[name]
        if self.lookup is not None:
            return self.lookup(name)
        raise KeyError(name)

    def __setitem__(self, name: str, value):
        self.vars[name] = value

    def child(self, **vars) -> Context:
        return Context(self.lookup, **{**self.vars, **vars})


def _attr(value, part: str):
    if value is None:
        return None
    if value is WILD:
        return WILD
    if isinstance(value, dict):
        return value.get(part)
    return getattr(value, part, None)


@dataclass(eq=False)
class Expr:
    """A compiled expression: call it with a context."""

    text: str
    fn: Callable
    names: set = field(default_factory=set)     # top-level names it reads
    calls: set = field(default_factory=set)     # functions it calls
    constant: bool = False
    value: Any = None                           # when constant

    def __call__(self, ctx):
        return self.value if self.constant else self.fn(ctx)

    def __repr__(self):
        return f"Expr({self.text!r})"


class _Wild:
    """A value that matches anything: for asking whether an ability could
    ever apply to some kind of test (a policy's question), with the parts not
    known yet left wild."""

    def __repr__(self):
        return "WILD"


WILD = _Wild()


def _any_of(left, right) -> bool:
    if left is WILD or right is WILD:
        return True
    items = right if isinstance(right, (list, tuple, set, frozenset)) else [right]
    if isinstance(left, (list, tuple, set, frozenset)):
        return any(x in items for x in left)
    return left in items


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return 0 if v is None else v
    return v


def _wild(op):
    return lambda a, b: True if a is WILD or b is WILD else op(a, b)


_COMPARE = {
    "==": _wild(operator.eq), "!=": _wild(operator.ne),
    "<": _wild(lambda a, b: _num(a) < _num(b)), "<=": _wild(lambda a, b: _num(a) <= _num(b)),
    ">": _wild(lambda a, b: _num(a) > _num(b)), ">=": _wild(lambda a, b: _num(a) >= _num(b)),
    "??": _any_of, "!??": _wild(lambda a, b: not _any_of(a, b)),
}
_ARITH = {"+": lambda a, b: _num(a) + _num(b), "-": lambda a, b: _num(a) - _num(b),
          "*": lambda a, b: _num(a) * _num(b),
          "/": lambda a, b: _num(a) // _num(b) if _num(b) else 0,
          "%": lambda a, b: _num(a) % _num(b) if _num(b) else 0}


class _Parser:
    def __init__(self, text: str, functions: dict):
        self.text = text
        self.functions = functions
        try:
            self.tokens: list[Token] = tokenize(text)
        except QueryError as e:
            raise ExprError(f"{e} in {text!r}") from None
        self.i = 0
        self.names: set = set()
        self.calls: set = set()
        self.paths: set = set()     # dotted names, e.g. "test.margin"

    def peek(self) -> Token:
        return self.tokens[self.i]

    def take(self) -> Token:
        t = self.tokens[self.i]
        self.i += 1
        return t

    def is_op(self, *ops) -> bool:
        t = self.peek()
        return t.kind == "op" and t.value in ops

    def is_word(self, word: str) -> bool:
        t = self.peek()
        return t.kind == "ident" and t.value == word

    def expect(self, op: str):
        if not self.is_op(op):
            raise ExprError(f"Expected '{op}' at {self.peek().pos} in {self.text!r}")
        self.take()

    def parse(self) -> Callable:
        fn = self.or_()
        if self.peek().kind != "end":
            raise ExprError(f"Unexpected {self.peek().value!r} at {self.peek().pos} in {self.text!r}")
        return fn

    def or_(self):
        left = self.and_()
        while self.is_op("|") or self.is_word("or"):
            self.take()
            right = self.and_()
            left = (lambda a, b: lambda ctx: a(ctx) or b(ctx))(left, right)
        return left

    def and_(self):
        left = self.not_()
        while self.is_op("&") or self.is_word("and"):
            self.take()
            right = self.not_()
            left = (lambda a, b: lambda ctx: a(ctx) and b(ctx))(left, right)
        return left

    def not_(self):
        if self.is_word("not"):
            self.take()
            inner = self.not_()
            return lambda ctx: not inner(ctx)
        return self.compare()

    def compare(self):
        left = self.sum_()
        if self.peek().kind == "op" and self.peek().value in ("=", "?", "!?", "!=="):
            raise ExprError(f"Use == or ?? (not {self.peek().value}) in {self.text!r}")
        if self.peek().kind == "op" and self.peek().value in _COMPARE:
            op = _COMPARE[self.take().value]
            right = self.sum_()
            return lambda ctx: op(left(ctx), right(ctx))
        return left

    def sum_(self):
        left = self.product()
        while self.is_op("+", "-"):
            op = _ARITH[self.take().value]
            right = self.product()
            left = (lambda a, b, f: lambda ctx: f(a(ctx), b(ctx)))(left, right, op)
        return left

    def product(self):
        left = self.unary()
        while self.is_op("*", "/", "%"):
            op = _ARITH[self.take().value]
            right = self.unary()
            left = (lambda a, b, f: lambda ctx: f(a(ctx), b(ctx)))(left, right, op)
        return left

    def unary(self):
        if self.is_op("-"):
            self.take()
            inner = self.unary()
            return lambda ctx: -_num(inner(ctx))
        return self.primary()

    def primary(self):
        t = self.take()
        if t.kind in ("num", "str"):
            v = t.value
            return lambda ctx: v
        if t.kind == "op" and t.value == "(":
            inner = self.or_()
            self.expect(")")
            return inner
        if t.kind == "op" and t.value == "[":
            items = []
            while not self.is_op("]"):
                items.append(self.or_())
                if not self.is_op("]"):
                    self.expect(",")
            self.take()
            return lambda ctx: [f(ctx) for f in items]
        if t.kind == "ident":
            name = t.value
            if self.is_op("("):
                self.take()
                args = []
                while not self.is_op(")"):
                    args.append(self.or_())
                    if not self.is_op(")"):
                        self.expect(",")
                self.take()
                if name not in self.functions:
                    raise ExprError(f"Unknown function '{name}' in {self.text!r}")
                self.calls.add(name)
                f = self.functions[name]
                return lambda ctx: f(ctx, *(a(ctx) for a in args))
            if name in CONSTANTS:
                v = CONSTANTS[name]
                return lambda ctx: v
            first, *rest = name.split(".")
            self.names.add(first)
            if rest:
                self.paths.add((first, rest[0]))
            if not rest:
                return lambda ctx: ctx.get(first)

            def path(ctx, first=first, rest=tuple(rest)):
                v = ctx.get(first)
                for part in rest:
                    v = _attr(v, part)
                return v
            return path
        raise ExprError(f"Unexpected {'end' if t.kind == 'end' else repr(t.value)} at {t.pos} in {self.text!r}")


def compile_expr(source, functions: dict | None = None, names: set | None = None,
                 attrs: dict | None = None) -> Expr:
    """Compile an expression (a string, or a plain number/bool for a constant).
    `functions` adds game functions to the built-ins; `names`, when given, is
    every top-level name the expression may read (others are an error);
    `attrs` maps a name to the attributes it has (`test` -> {"kind", ...})."""
    if isinstance(source, bool) or isinstance(source, (int, float)) or source is None:
        return Expr(repr(source), lambda ctx: source, constant=True, value=source)
    if not isinstance(source, str) or not source.strip():
        raise ExprError(f"Expected an expression, got {source!r}")
    p = _Parser(source, {**BUILTINS, **(functions or {})})
    fn = p.parse()
    if names is not None:
        unknown = sorted(p.names - names)
        if unknown:
            raise ExprError(f"Unknown name{'s' if len(unknown) > 1 else ''} {', '.join(map(repr, unknown))} "
                            f"in {source!r}")
    for first, part in sorted(p.paths):
        allowed = (attrs or {}).get(first)
        if allowed is not None and part not in allowed:
            import difflib
            close = difflib.get_close_matches(part, sorted(allowed), n=1)
            raise ExprError(f"'{first}' has no '{part}'" + (f" (did you mean '{first}.{close[0]}'?)" if close else "")
                            + f" in {source!r}")
    e = Expr(source, fn, p.names, p.calls)
    if not p.names and not p.calls:
        e.constant, e.value = True, fn(None)
    return e
