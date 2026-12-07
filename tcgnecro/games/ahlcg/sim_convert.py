"""Convert Arkham simulator effects from the old format (one key per
behaviour: pump, reactions, trigger...) to the current one (abilities with
when / if / cost / do).

The simulator runs this on old-format entries as they load (servers' own
data/custom/ahlcg/sim_effects.json keeps working, with a warning). To
rewrite a file:

    python -m tcgnecro.games.ahlcg.sim_convert path/to/sim_effects.json

Every old key has one translation, so a converted table simulates exactly as
the old one did (tests/test_sim_golden.py checks this).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

OLD_KEYS = {
    "commit", "commit_only", "skill_bonus", "action_bonus", "uses", "abilities", "pump", "reactions",
    "turn_start", "extra_actions", "enter", "hand_size", "slots", "opening_play", "if_controls", "play", "test",
    "trigger", "rescue", "failed", "passed", "after_play", "cost", "icons_from", "icons_when", "icons_traits",
    "token_bonus", "refill", "if_hand", "opening_hand", "start_resources", "play_actions", "discard_end",
    "cancel", "cancel_gain", "cancel_if_lethal", "commit_if", "icons_damage", "self_heal", "health_bonus",
    "sanity_bonus",
}
# Keys only the old format had: an entry with any of them is old.
OLD_ONLY = OLD_KEYS - {"slots", "hand_size", "extra_actions", "opening_play", "cost", "start_resources",
                       "opening_hand", "play_actions", "discard_end", "commit_if", "abilities"}
RESULT_ORDER = ("resources", "draw", "clues", "damage", "actions")
RESULT_KEYS = set(RESULT_ORDER) | {"heal", "heal_damage", "heal_horror", "take_damage", "take_horror"}
# Keys of old abilities, reactions and pumps that aren't results.
CONTROL_KEYS = {"by", "after", "when", "exhaust", "tokens", "use", "cancel", "traits"}
OLD_ABILITY_KEYS = {
    "action", "skill", "base", "add_skill", "bonus", "actions", "use", "exhaust", "discard", "discard_on",
    "success", "better", "instead", "damage_by_margin", "retry", "end_turn_on", "return_by", "return_on_fail",
    "auto", "defeat", "ready_on_fail", "keep_by", "use_unless_by", "discard_end", "horror_on", "damage_on",
    "fast", "pay",
}
PUMP_KEYS = {"skills", "when", "cost", "value", "value_when", "min_hand", "free", "use", "max", "exhaust", "own",
             "traits", "value_traits"}


class ConvertError(ValueError):
    """An old-format entry too broken to convert."""


def is_old(entry: dict) -> bool:
    if any(k in OLD_ONLY for k in entry):
        return True
    # Old abilities were actions ({"action": "fight", ...}); new ones have "when".
    if any(isinstance(a, dict) and "when" not in a for a in entry.get("abilities", []) or []):
        return True
    # commit_if was a {"sanity_left": N} object; now it's an expression.
    return isinstance(entry.get("commit_if"), dict)


def effects(result: dict | None) -> list:
    """An old result {clues, damage, draw, ...} as a `do` list, in the order
    the old engine applied it."""
    if not result:
        return []
    if not isinstance(result, dict):
        raise ConvertError(f"a result should be an object, not {result!r}")
    out = [{k: result[k]} for k in RESULT_ORDER if result.get(k)]
    heal = {k: result[src] for k, src in (("damage", "heal_damage"), ("horror", "heal_horror"), ("either", "heal"))
            if result.get(src)}
    if heal:
        out.append({"heal": heal})
    take = {k: result[src] for k, src in (("damage", "take_damage"), ("horror", "take_horror")) if result.get(src)}
    if take:
        out.append({"take": take})
    # Unknown keys pass through, so checking the new entry names them.
    out += [{k: v} for k, v in result.items() if k not in RESULT_KEYS and k not in CONTROL_KEYS]
    return out


def _kind(when: str) -> str:
    return f"test.kind == '{when}'"


def _and(*parts) -> str | None:
    parts = [p for p in parts if p]
    if not parts:
        return None
    return " & ".join(f"({p})" if " | " in p else p for p in parts)


def _list(items) -> str:
    return "[" + ", ".join(f"'{x}'" for x in items) + "]"


def _ability(when: str, cond=None, cost=None, do=None, **fields) -> dict:
    a = {"when": when}
    if cond:
        a["if"] = cond
    if cost:
        a["cost"] = cost
    if do:
        a["do"] = do
    a.update({k: v for k, v in fields.items() if v is not None})
    return a


def _test(a: dict) -> dict:
    """The `test` part of an old action ability (asset ability or event test)."""
    t = {k: a[k] for k in ("action", "skill", "base", "add_skill", "bonus", "auto", "instead", "damage_by_margin",
                           "retry", "defeat", "discard_end") if k in a}
    if a.get("success"):
        t["success"] = effects(a["success"])
    if a.get("better"):
        t["better"] = {"by": a["better"].get("by"), "do": effects(a["better"])}
    tokens: dict = {}
    for key, eff in (("discard_on", {"discard_self": True}), ("end_turn_on", {"end_turn": True}),
                     ("horror_on", {"take": {"horror": 1}}), ("damage_on", {"take": {"damage": 1}})):
        for tok in a.get(key, []):
            tokens.setdefault(tok, []).append(eff)
    if tokens:
        t["tokens"] = tokens
    if a.get("keep_by") is not None:
        t["keep_if"] = f"test.passed & test.margin >= {a['keep_by']}"
    if a.get("use_unless_by") is not None:
        t["refund_use_if"] = f"test.passed & test.margin >= {a['use_unless_by']}"
    if a.get("ready_on_fail"):
        t["ready_if"] = "not test.passed"
    back = []
    if a.get("return_by") is not None:
        back.append(f"test.passed & test.margin >= {a['return_by']}")
    if a.get("return_on_fail"):
        back.append("not test.passed")
    if back:
        t["return_if"] = " | ".join(back)
    t.update({k: v for k, v in a.items() if k not in OLD_ABILITY_KEYS})   # unknown: let the check name it
    return t


def _cost(a: dict, actions_default: int = 1) -> dict:
    cost = {}
    actions = 0 if a.get("fast") else a.get("actions", actions_default)
    if actions != 1:
        cost["actions"] = actions
    if a.get("use"):
        cost["use"] = a["use"]
    if a.get("exhaust"):
        cost["exhaust"] = True
    if a.get("discard"):
        cost["discard_self"] = True
    return cost


def convert(e: dict) -> dict:
    """One entry, old format to current. Unknown keys pass through, so the
    new format's checks name them; ConvertError for what can't be read."""
    try:
        return _convert(e)
    except (KeyError, TypeError, AttributeError) as x:
        raise ConvertError(f"old-format entry can't be read ({type(x).__name__}: {x})") from None


def _convert(e: dict) -> dict:
    out: dict = {k: e[k] for k in ("name", "note") if k in e}
    out.update({k: v for k, v in e.items() if k not in OLD_KEYS and k not in ("name", "note")})
    for k in ("slots", "hand_size", "extra_actions", "start_resources", "opening_hand", "opening_play", "cost",
              "play_actions", "discard_end"):
        if k in e:
            out[k] = e[k]
    if "uses" in e:
        out["counters"] = {"uses": e["uses"]}
    icons = {}
    for old, new in (("icons_from", "from"), ("icons_when", "when"), ("icons_traits", "traits"),
                     ("icons_damage", "per_damage")):
        if old in e:
            icons[new] = e[old]
    if icons:
        out["icons"] = icons
    commit_if = []
    if e.get("commit_only", "any") != "any":
        commit_if.append(_kind(e["commit_only"]))
    ci = e.get("commit_if")
    if isinstance(ci, dict):
        commit_if += [f"{k} <= {v}" for k, v in ci.items()]
    elif isinstance(ci, str):
        commit_if.append(ci)
    if commit_if:
        out["commit_if"] = _and(*commit_if)

    abilities = []
    # Constant bonuses while in play.
    skill_do = []
    if e.get("skill_bonus"):
        skill_do.append({"skill": e["skill_bonus"]})
    for kind, bonus in e.get("action_bonus", {}).items():
        skill_do.append({"skill": bonus, "if": _kind(kind) if kind != "any" else "false"})
    if skill_do:
        cond = _and(f"controls({_list(e['if_controls'])})" if e.get("if_controls") else None,
                    f"hand >= {e['if_hand']}" if e.get("if_hand") else None)
        abilities.append(_ability("constant", cond, do=skill_do))
    other = [{k: e[old]} for k, old in (("health", "health_bonus"), ("sanity", "sanity_bonus")) if e.get(old)]
    if e.get("token_bonus"):
        other.append({"token": e["token_bonus"]})
    if other:
        abilities.append(_ability("constant", do=other))

    # Actions on the asset.
    for a in e.get("abilities", []):
        if a.get("action") in ("resources", "heal"):
            abilities.append(_ability("action", cost=_cost(a), do=effects(a.get("success")), use_for=a["action"]))
        else:
            abilities.append(_ability("action", cost=_cost(a), do=effects(a.get("pay")), test=_test(a)))
            if a.get("action") is None:
                raise ConvertError("an ability needs 'action'")

    # Events.
    play = effects(e.get("play"))
    if "test" in e:
        t = e["test"]
        abilities.append(_ability("action", cost={"play": True, **_cost(t)}, do=play + effects(t.get("pay")),
                                  test=_test(t)))
    elif e.get("trigger"):
        trig = e["trigger"]
        cost = {"play": True}
        if trig == "defeat":
            abilities.append(_ability("enemy_defeated", cost=cost, do=play))
        elif trig == "fail":
            abilities.append(_ability("would_fail", cost=cost, do=[{"rescue": e.get("rescue", 0)}] + play))
        elif trig in ("failed", "passed"):
            cond = e.get(trig, {})
            parts = ["test.passed" if trig == "passed" else "not test.passed"]
            if cond.get("when", "any") != "any":
                parts.append(_kind(cond["when"]))
            if cond.get("by") is not None:
                parts.append(f"test.margin >= {cond['by']}" if trig == "passed" else f"test.margin >= -{cond['by']}")
            abilities.append(_ability("after_test", _and(*parts), cost, play))
        elif trig == "damaged":
            do = [{"cancel": e.get("cancel", 0)}] + play
            if e.get("cancel_gain") == "resources":
                do.append({"resources": "cancelled"})
            abilities.append(_ability("would_take_damage", "lethal" if e.get("cancel_if_lethal") else None, cost, do))
        elif trig == "attack":
            abilities.append(_ability("enemy_attack", cost=cost, do=[{"cancel_attack": True}] + play))
        elif trig == "attacked":
            abilities.append(_ability("attacked", cost=cost, do=play))
        elif trig == "treachery":
            abilities.append(_ability("treachery", cost=cost, do=[{"cancel_treachery": True}] + play))
        else:
            raise ConvertError(f"'trigger' should be defeat, fail, failed, passed, damaged, attack, attacked "
                               f"or treachery, not {trig!r}")
    elif "play" in e:
        abilities.append(_ability("play", do=play))
    for key in ("failed", "passed"):
        if key in e and e.get("trigger") != key:
            raise ConvertError(f"'{key}' needs \"trigger\": \"{key}\"")

    # Spending resources or uses during a test.
    if "pump" in e:
        p = e["pump"]
        parts = [f"test.skill ?? {_list(p.get('skills', []))}"]
        if p.get("when"):
            parts.append(f"test.kind ?? {_list(p['when'])}")
        if p.get("min_hand"):
            parts.append(f"hand >= {p['min_hand']}")
        if p.get("own"):
            parts.append("test.source == self")
        if p.get("traits"):
            parts.append(f"test.traits ?? {_list(p['traits'])}")
        value = p.get("value", 1)
        if p.get("value_when"):
            for kind, v in p["value_when"].items():
                value = f"pick({_kind(kind)}, {v}, {value})"
        if p.get("value_traits"):
            vt = p["value_traits"]
            value = f"pick(test.traits ?? {_list(vt['traits'])}, {vt['value']}, {value})"
        cost = {}
        if p.get("cost", 1):
            cost["resources"] = p.get("cost", 1)
        if p.get("use"):
            cost["use"] = p["use"]
        if p.get("exhaust"):
            cost["exhaust"] = True
        limit = {"per": "test", "max": p["max"]} if p.get("max") is not None else None
        ab = _ability("during_test", _and(*parts), cost, [{"boost": value}], limit=limit, free=p.get("free"))
        ab.update({k: v for k, v in p.items() if k not in PUMP_KEYS})
        abilities.append(ab)

    # Reactions on assets.
    for r in e.get("reactions", []):
        after = r["after"]
        cost = {}
        if r.get("use"):
            cost["use"] = r["use"]
        if r.get("exhaust"):
            cost["exhaust"] = True
        do = effects(r)
        if after in ("success", "fail"):
            parts = ["test.passed" if after == "success" else "not test.passed"]
            if r.get("when", "any") != "any":
                parts.append(_kind(r["when"]))
            if after == "success" and r.get("by"):
                parts.append(f"test.margin >= {r['by']}")
            abilities.append(_ability("after_test", _and(*parts), cost, do))
        elif after == "token":
            if not r.get("tokens"):
                raise ConvertError("a reaction with 'after': 'token' needs 'tokens'")
            abilities.append(_ability("token_revealed", f"token ?? {_list(r['tokens'])}", cost, do))
        elif after == "hurt":
            abilities.append(_ability("damage_taken", cost=cost, do=do))
        elif after == "attack":
            if r.get("cancel"):
                abilities.append(_ability("enemy_attack", cost=cost, do=[{"cancel_attack": True}]))
        elif after == "attacked":
            abilities.append(_ability("attacked", cost=cost, do=do))
        else:
            raise ConvertError(f"a reaction's 'after' should be success, fail, token, hurt, attack or attacked, "
                               f"not {after!r}")

    # Skills: what committing does.
    if "commit" in e:
        c = e["commit"]
        kind = _kind(c["when"]) if c.get("when", "any") != "any" else None
        if c.get("better"):
            if "by" not in c["better"]:
                raise ConvertError("commit.better needs 'by'")
            by = c["better"]["by"]
            abilities.append(_ability("committed", _and("test.passed", f"test.margin >= {by}", kind),
                                      do=effects(c["better"])))
            if c.get("success"):
                abilities.append(_ability("committed", _and("test.passed", f"test.margin < {by}", kind),
                                          do=effects(c["success"])))
        elif c.get("success"):
            abilities.append(_ability("committed", _and("test.passed", kind), do=effects(c["success"])))
        if c.get("fail"):
            abilities.append(_ability("committed", _and("not test.passed", kind), do=effects(c["fail"])))
        back = []
        if c.get("return_by") is not None:
            back.append(f"test.passed & test.margin >= {c['return_by']}")
        if c.get("return_on_fail"):
            back.append("not test.passed")
        if back:
            abilities.append(_ability("committed", " | ".join(back), do=[{"return_to_hand": True}]))

    if e.get("refill"):
        abilities.append(_ability("round_start", do=[{"refill": True}]))
    if e.get("enter"):
        abilities.append(_ability("enter", do=effects(e["enter"])))
    if e.get("turn_start"):
        abilities.append(_ability("turn_start", do=effects(e["turn_start"])))
    if e.get("self_heal"):
        abilities.append(_ability("turn_start", do=[{"heal_self": e["self_heal"]}]))
    if e.get("after_play"):
        ap = dict(e["after_play"])
        traits = ap.pop("traits")
        abilities.append(_ability("card_played", f"played.traits ?? {_list(traits)}", do=effects(ap)))
    if abilities:
        out["abilities"] = abilities
    return out


def upgrade(entry: dict) -> dict | None:
    """For the loader: the converted entry if it's in the old format."""
    return convert(entry) if is_old(entry) else None


def convert_file(path: Path) -> int:
    data = json.loads(path.read_text())
    n = 0
    for code, e in data.items():
        if not code.startswith("_") and isinstance(e, dict) and is_old(e):
            data[code] = convert(e)
            n += 1
    path.write_text(dumps(data))
    return n


def dumps(data: dict) -> str:
    """The table as JSON, one card per line (abilities on their own lines when
    there are several), so diffs stay readable."""
    lines = []
    items = list(data.items())
    for i, (code, e) in enumerate(items):
        comma = "," if i < len(items) - 1 else ""
        if not isinstance(e, dict) or len(e.get("abilities", [])) <= 1:
            lines.append(f"  {json.dumps(code)}: {json.dumps(e, ensure_ascii=False)}{comma}")
            continue
        head = {k: v for k, v in e.items() if k != "abilities"}
        inner = json.dumps(head, ensure_ascii=False)[1:-1]
        abilities = ",\n".join(f"    {json.dumps(a, ensure_ascii=False)}" for a in e["abilities"])
        sep = ", " if inner else ""
        lines.append(f"  {json.dumps(code)}: {{{inner}{sep}\"abilities\": [\n{abilities}\n  ]}}{comma}")
    return "{\n" + "\n".join(lines) + "\n}\n"


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        print(f"{arg}: converted {convert_file(Path(arg))} entries")
