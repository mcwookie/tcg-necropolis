"""Golden reports for the Arkham simulator: fixed decks, settings and seeds
whose reports are fingerprinted in tests/fixtures/sim_golden_reports.json and
checked by tests/test_sim_golden.py.

They pin the simulator's behaviour while its internals change (the effects
engine rework kept every report identical). When a change is meant to alter
results, regenerate them and say so in the commit:

    .venv/bin/python -m tests.sim_golden [full-reports.json]

(the optional path gets the full reports, to diff against an earlier run).

Decks are built from tests/fixtures/sim_golden_cards.json: every card with an
entry in sim_effects.json, 15 different cards (2 copies each) per deck, plus a
weakness, cycling through a few investigators and setting profiles so every
effect runs under several rules.
"""

import dataclasses
import hashlib
import json
import random
import sys
from pathlib import Path

from tcgnecro.deckbuilder import simulate as core
from tcgnecro.deckbuilder.model import Deck
from tcgnecro.games.ahlcg import simulate as sim
from tcgnecro.games.ahlcg.deckbuilder import PLUGIN as AH

DATA = Path(__file__).parent / "fixtures"
CARDS = DATA / "sim_golden_cards.json"
REPORTS = DATA / "sim_golden_reports.json"
INVESTIGATORS = ["01001", "01002", "01004", "01005", "02003"]
WEAKNESSES = ["01096", "01097", "01098"]
PER_DECK = 15
PROFILES = [
    {"action": "investigate", "commit": "p75"},
    {"action": "fight", "commit": "max", "enemy_attacks": "engaged", "enemy_damage": 2, "enemy_horror": 1},
    {"action": "evade", "commit": "p50", "treachery": "agility", "treachery_damage": 1, "treachery_horror": 1},
    {"action": "investigate", "commit": "max", "enemy_attacks": "always", "enemy_damage": 1, "enemy_horror": 2,
     "mulligan": False, "bag": "custom", "custom_bag": "+1 0 0 -1 -2 -3 -4 skull cultist tablet auto_fail elder_sign"},
    {"action": "fight", "commit": "none", "difficulty": 4, "enemy_health": 2},
    {"action": "investigate", "commit": "p75", "difficulty": 2, "treachery": "willpower",
     "treachery_damage": 0, "treachery_horror": 2, "challenges": ["investigate", "fight", "evade", "willpower",
                                                                   "agility", "combat", "intellect"]},
]


class Params(dict):
    def getlist(self, key):
        value = self.get(key)
        return value if isinstance(value, list) else ([value] if value is not None else [])


def pool():
    cards = json.loads(CARDS.read_text())["cards"]
    return AH.build_pool([(c["code"], c["name"], c) for c in cards]), cards


def cases(cards: list) -> list[tuple[str, Deck, dict]]:
    effects = {k for k in json.loads((Path(sim.__file__).parent / "sim_effects.json").read_text())
               if not k.startswith("_")}
    codes = sorted(c["code"] for c in cards if c["code"] in effects)
    random.Random(1).shuffle(codes)
    out = []
    for i in range(0, len(codes), PER_DECK):
        n = i // PER_DECK
        slots = {code: 2 for code in codes[i:i + PER_DECK]}
        slots[WEAKNESSES[n % len(WEAKNESSES)]] = 1
        deck = Deck(id=f"g{n}", game="ahlcg", name=f"g{n}", identity=INVESTIGATORS[n % len(INVESTIGATORS)],
                    slots=slots)
        v = core.parse_settings(sim.settings(), Params())
        v.update(runs=120, rounds=8, seed=str(100 + n))
        v.update(PROFILES[n % len(PROFILES)])
        out.append((f"deck {n}", deck, v))
    return out


def as_data(report) -> dict:
    d = dataclasses.asdict(report)
    d.pop("seconds", None)
    return d


def fingerprint(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def reports() -> dict:
    p, cards = pool()
    return {name: as_data(sim.run(deck, p, v)) for name, deck, v in cases(cards)}


if __name__ == "__main__":
    # Full reports to the path given (handy for diffing), fingerprints to the repo.
    full = reports()
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(full, indent=1, sort_keys=True))
    REPORTS.write_text(json.dumps({k: fingerprint(v) for k, v in full.items()}, indent=1, sort_keys=True) + "\n")
    print(f"wrote {REPORTS}")
