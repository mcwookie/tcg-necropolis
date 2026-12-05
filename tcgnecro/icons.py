"""Game icons: SVG files in static/icons/<game id>/<name>.svg.

Arkham's set (from ArkhamDivider) covers card text symbols ([action],
[per_investigator]...), classes, slots, skills, and every campaign and
encounter set. `icon()` draws one as a CSS mask, so it takes the color of
the text around it (or the class color its CSS gives it); a game or name
with no file draws nothing, and callers fall back to text.
"""

import html
import threading
import unicodedata
import re
from pathlib import Path

from markupsafe import Markup

ICON_DIR = Path(__file__).parent / "static" / "icons"

_names: dict[str, frozenset[str]] = {}
_lock = threading.Lock()


def names(game_id: str) -> frozenset[str]:
    """Every icon name a game has (file names without .svg)."""
    with _lock:
        if game_id not in _names:
            folder = ICON_DIR / game_id
            _names[game_id] = frozenset(p.stem for p in folder.glob("*.svg")) if folder.is_dir() else frozenset()
        return _names[game_id]


INVERTED = "~inv"   # suffix on a name: draw the icon with its colors reversed


def has(game_id: str, name: str | None) -> bool:
    return bool(name) and name.removesuffix(INVERTED) in names(game_id)


def url(game_id: str, name: str) -> str:
    from tcgnecro.templating import static_url
    return static_url(f"icons/{game_id}/{name}.svg")


def icon(game_id: str, name: str | None, title: str | None = None, css: str = "") -> Markup:
    """<span> drawing the icon, or "" when the game has no such icon."""
    if not has(game_id, name):
        return Markup("")
    inverted = name.endswith(INVERTED)
    name = name.removesuffix(INVERTED)
    label = html.escape(title or name.replace("_", " "))
    glyph = (f'<span class="gi gi-{html.escape(name)} {html.escape(css)}" role="img" '
             f'aria-label="{label}" title="{label}" style="--gi: url(\'{url(game_id, name)}\')"></span>')
    if inverted:   # light icon on a dark disc
        glyph = f'<span class="gi-inv" title="{label}">{glyph}</span>'
    return Markup(glyph)


def slug(text: str) -> str:
    """'Cult of Umôrdhoth' -> 'cult_of_umordhoth', the way icon files are named."""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", text.lower().replace("'", "")).strip("_")
