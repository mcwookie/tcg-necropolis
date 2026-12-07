"""Reading a game's effects table: the bundled JSON file with the server's
own file (data/custom/<game>/...) laid over it.

An entry in the server's file replaces the bundled one for that code, `null`
removes it, and codes of custom cards work too. Entries with problems are
skipped and reported; the rest still load. A game that changed its format
can pass `upgrade` to read entries written the old way (with a warning).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from tcgnecro.deckbuilder.effects.core import Entry, Vocabulary, compile_table


def read_table(bundled: Path, override: Path | None = None) -> tuple[dict, list[str]]:
    """(raw entries, warnings): bundled, then the override laid over it."""
    warnings = []
    table = {k: v for k, v in json.loads(bundled.read_text()).items() if not k.startswith("_")}
    if override is not None and override.exists():
        try:
            extra = json.loads(override.read_text())
            if not isinstance(extra, dict):
                raise ValueError("should be a JSON object keyed by card code")
        except (OSError, ValueError) as e:
            warnings.append(f"{override.name}: not used ({e})")
            extra = {}
        for code, entry in extra.items():
            if code.startswith("_"):
                continue
            if entry is None:
                table.pop(code, None)
            else:
                table[code] = entry
    return table, warnings


def load_table(vocab: Vocabulary, bundled: Path, override: Path | None = None,
               upgrade: Callable[[dict], dict | None] | None = None) -> tuple[dict[str, Entry], list[str]]:
    """(compiled entries, warnings). `upgrade(raw)` returns the entry in the
    current format if it was written in an old one, else None."""
    table, warnings = read_table(bundled, override)
    old, broken = [], []
    if upgrade is not None:
        for code, raw in list(table.items()):
            if isinstance(raw, dict):
                try:
                    new = upgrade(raw)
                except ValueError as e:
                    broken.append(f"{code} ({raw.get('name', '?')}): {e}")
                    del table[code]
                    continue
                if new is not None:
                    table[code] = new
                    old.append(code)
    entries, problems = compile_table(vocab, table)
    problems = broken + problems
    if old:
        warnings.append(f"{len(old)} card effect{'s' if len(old) != 1 else ''} in the old format "
                        f"({', '.join(sorted(old)[:5])}{'...' if len(old) > 5 else ''}) were converted "
                        "as they loaded; convert the file to the current format to silence this.")
    warnings += [f"Card effect skipped: {p}" for p in problems]
    return entries, warnings
