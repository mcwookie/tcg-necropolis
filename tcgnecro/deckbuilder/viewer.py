"""The card viewer: a game's whole card pool, browsed like the deck builder's
card list but with no deck loaded. Linked from each game's page.

    GET /games/{game}/cards            the page (filters + list)
    GET /games/{game}/cards/list       the list fragment the filter form fetches
    GET /games/{game}/cards/{card_id}  a card's detail, for the popup

It reuses the builder's filter form, card rows, BuildQL and detail popup.
What's different:

- No deck, so no +/- controls and no toggles that need one ("Only cards my
  investigator can take" and the like). "Only cards I own" stays, but starts
  switched off: the viewer is for looking at everything.
- A Sets filter (`set=<pack id>`, any number of them): cards with a version
  in any chosen pack, the same way the Collection page counts a pack's cards
  (so a repackaged box shows the cards it reprints).
- "Group by set" (`group=set`): one heading per pack, in catalog order, cards
  in their set number order. A card in several of the chosen packs is listed
  under the first.
- Every card in the catalog, not just the deck builder's pool: encounter and
  scenario cards (locations, enemies, villains...), bonded cards and the like,
  so a pack can be browsed and printed whole. The plugin's build_card leaves
  those out, so they get plain DeckCards here (`_extra_cards`), grouped by
  their own type and shown without the game's colors and badges
  (ViewerPlugin). `show=deck` / `show=other` narrows to one kind or the other.
"""

import threading

import json
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from tcgnecro import db, ownership
from tcgnecro.decklist import CardRequest, pack_cards, pick_printings
from tcgnecro.deckbuilder import filters
from tcgnecro.deckbuilder.model import Deck, DeckCard, Pool
from tcgnecro.deckbuilder.routes import _game, _owned, _page_groups, _run_query
from tcgnecro.games import display_rotation
from tcgnecro.templating import templates

router = APIRouter(prefix="/games/{game_id}/cards")

GROUPINGS = [("type", "Card type"), ("set", "Set")]
SHOW = [("all", "All cards"), ("deck", "Cards for decks"), ("other", "Other cards (encounter, scenario…)")]
TYPE_KEYS = ("type_code", "card_type", "type", "kind")   # where catalogs keep a card's type
EXTRA = "_viewer_extra"   # attrs flag on cards the deck builder's pool leaves out

_cache: dict[str, tuple[Pool, Pool]] = {}   # game -> (deck builder pool, viewer pool)
_lock = threading.Lock()


def _viewer_pool(conn, game_id: str, plugin, pool: Pool) -> Pool:
    """The deck builder's pool plus every other catalog card (except reprint
    codes and other aliases, which the pool already shows as their card).
    Rebuilt whenever the deck builder's pool is."""
    with _lock:
        cached = _cache.get(game_id)
        if cached and cached[0] is pool:
            return cached[1]
    extras: dict[str, DeckCard] = {}
    for r in conn.execute("SELECT id, title, attrs FROM cards WHERE game_id = ?", (game_id,)):
        if r["id"] in pool.cards or pool.resolve(r["id"]) != r["id"]:
            continue
        raw = json.loads(r["attrs"]) if r["attrs"] else {}
        kind = next((str(raw[k]) for k in TYPE_KEYS if raw.get(k)), "other").lower().replace(" ", "_")
        name = raw.get("name") or r["title"]
        if raw.get("subname") and raw.get("subname") != name:
            name = f"{name}: {raw['subname']}"
        attrs = {**raw, "name": name, "traits": raw.get("traits") or "", "text": raw.get("text") or "",
                 "kind": kind, EXTRA: True}
        card = DeckCard(r["id"], r["title"], name, attrs, raw)
        card.rotate = display_rotation(game_id, raw, "front")
        extras[card.id] = card
    images = dict(pool.images)
    for r in conn.execute(
        "SELECT card_id, file_path FROM images WHERE game_id = ? AND side = 'front' ORDER BY has_bleed DESC",
        (game_id,),
    ):
        if r["card_id"] in extras:
            images[r["card_id"]] = str(db.image_path(r["file_path"]))
    built = Pool({**pool.cards, **extras}, aliases=pool.aliases, images=images)
    with _lock:
        _cache[game_id] = (pool, built)
    return built


def is_extra(card: DeckCard) -> bool:
    return bool(card.get(EXTRA))


class ViewerPlugin:
    """The game's plugin, except for cards it never built (`is_extra`): those
    get plain display, since the plugin's hooks expect the attrs its own
    build_card fills in."""

    def __init__(self, plugin):
        self._plugin = plugin

    def __getattr__(self, name):
        return getattr(self._plugin, name)

    def group_of(self, card):
        return card.get("kind") if is_extra(card) else self._plugin.group_of(card)

    def row_color(self, card):
        return None if is_extra(card) else self._plugin.row_color(card)

    def subtitle(self, card):
        if is_extra(card):
            return " · ".join(x for x in [card.get("kind", "").replace("_", " ").title(), card.get("traits")] if x)
        return self._plugin.subtitle(card)

    def badges(self, card):
        return [] if is_extra(card) else self._plugin.badges(card)

    def related_cards(self, card, pool):
        return [] if is_extra(card) else self._plugin.related_cards(card, pool)

    def detail_fields(self, card):
        if not is_extra(card):
            return self._plugin.detail_fields(card)
        raw = card.raw
        pack = raw.get("pack_name") or raw.get("pack_code") or raw.get("pack") or ""
        fields = [
            ("Type", card.get("kind", "").replace("_", " ").title()),
            ("Traits", raw.get("traits") or ""),
            ("Encounter set", raw.get("encounter_name") or raw.get("card_set_name") or ""),
            ("Pack", f"{pack} #{raw['position']}" if pack and raw.get("position") is not None else str(pack)),
            ("Code", card.id),
        ]
        return [(k, v) for k, v in fields if v]
NUMBER_SORT = ("number", "Set number")   # added to the game's sorts here


def _blank_deck(game_id: str) -> Deck:
    """Stands in for a deck where plugin hooks and templates expect one."""
    return Deck(id="", game=game_id, name="")


def _packs(conn, game_id: str) -> tuple[list[tuple[str, list]], dict[str, str]]:
    """([(group name, packs)], {pack id: name}), in catalog order."""
    groups = ownership.pack_groups(conn, game_id)
    return groups, {p["id"]: p["name"] for _, packs in groups for p in packs}


def _versions(conn, game_id: str, pool) -> dict[str, list[tuple[str, int, str]]]:
    """Pool card id -> [(pack id, position, catalog card id)] for every
    printing of it (reprint codes count for the card the pool shows)."""
    out: dict[str, list[tuple[str, int, str]]] = {}
    for r in conn.execute("SELECT card_id, pack_id, position FROM card_versions WHERE game_id = ?", (game_id,)):
        out.setdefault(pool.resolve(r["card_id"]), []).append((r["pack_id"], r["position"] or 0, r["card_id"]))
    return out


def _rows(request: Request, game_id: str, offset: int = 0) -> dict:
    """Context for the card list fragment (the viewer's version of
    routes._card_rows)."""
    plugin, base = _game(game_id)
    view = ViewerPlugin(plugin)
    deck = _blank_deck(game_id)
    params = request.query_params
    owned = _owned(request, game_id, base)
    values = filters.parse(plugin.config, params)
    if not params.getlist("f"):
        # First visit: the deck builder's checkbox defaults (Arkham's "asset,
        # event, skill") would hide most of the catalog; the viewer starts on all of it.
        values.update({f.key: [] for f in plugin.config.filters if f.type == "multiselect"})
    for f in plugin.config.filters:   # toggles other than "owned" need a deck
        if f.type == "toggle" and f.key != "owned":
            values[f.key] = False

    conn = db.connect()
    try:
        pool = _viewer_pool(conn, game_id, plugin, base)
        pack_groups, pack_names = _packs(conn, game_id)
        versions = _versions(conn, game_id, pool)
    finally:
        conn.close()
    pack_order = {pid: i for i, pid in enumerate(pack_names)}
    chosen = [p for p in dict.fromkeys(params.getlist("set")) if p in pack_names]
    grouping = params.get("group") if params.get("group") in dict(GROUPINGS) else GROUPINGS[0][0]

    show = params.get("show") if params.get("show") in dict(SHOW) else SHOW[0][0]
    cards = filters.apply(plugin, values, deck, pool, owned)
    if show != "all":
        cards = [c for c in cards if is_extra(c) == (show == "other")]
    if chosen:
        wanted = set(chosen)
        cards = [c for c in cards if any(p in wanted for p, _, _ in versions.get(c.id, ()))]
    query_text = params.get("query", "").strip()
    cards, query_error = _run_query(query_text, cards, deck, pool, owned)

    def first_printing(card: DeckCard) -> tuple[int, int, str, str]:
        """(pack order, position, pack id, catalog card id) of the card's
        first printing, among the chosen sets if any."""
        found = [(pack_order[p], pos, p, cid) for p, pos, cid in versions.get(card.id, ())
                 if p in pack_order and (not chosen or p in chosen)]
        return min(found) if found else (len(pack_order), 0, "", card.id)

    sorts = [s.key for s in plugin.config.sorts] + [NUMBER_SORT[0]]
    sort_key = params.get("sort") if params.get("sort") in sorts else (
        NUMBER_SORT[0] if grouping == "set" else sorts[0])
    if sort_key == NUMBER_SORT[0]:
        cards = filters.sort(cards, plugin.config, None)   # ties broken by the game's default sort
        cards.sort(key=lambda c: first_printing(c)[:2])
    else:
        cards = filters.sort(cards, plugin.config, sort_key)

    if grouping == "set":
        pack_ids = list(pack_names)
        group_of = {c.id: pack_ids[i] if (i := first_printing(c)[0]) < len(pack_ids) else "" for c in cards}
        rank = lambda g: pack_order.get(g, len(pack_order))
        label = lambda g: pack_names.get(g, "No set")
    else:
        group_of = {c.id: view.group_of(c) for c in cards}
        known = {g.value for g in plugin.config.groups}
        rank = plugin.config.group_order
        label = lambda g: plugin.config.group_label(g) if g in known else g.replace("_", " ").title()
    cards.sort(key=lambda c: (rank(group_of[c.id]), group_of[c.id]))
    group_counts: dict[str, int] = {}
    for c in cards:
        group_counts[group_of[c.id]] = group_counts.get(group_of[c.id], 0) + 1

    size = plugin.config.page_size or max(len(cards), 1)
    qs = (filters.query_string(plugin.config, values) + [("set", p) for p in chosen]
          + ([("show", show)] if show != SHOW[0][0] else [])
          + ([("query", query_text)] if query_text else [])
          + ([("sort", sort_key)] if params.get("sort") else [])
          + ([("group", grouping)] if grouping != GROUPINGS[0][0] else []))
    base = f"/games/{game_id}/cards"
    return {
        "browse": True,
        "deck": deck,
        "plugin": view,
        "pool": pool,
        "cards": cards[offset:offset + size],
        "page_groups": _page_groups(cards, offset, size, group_of, group_counts, plugin, label),
        "total": len(cards),
        "offset": offset,
        "next_offset": offset + size if offset + size < len(cards) else None,
        "query": urlencode(qs),
        "values": values,
        "query_text": query_text,
        "query_error": query_error,
        "section": "main",
        "sections": [],
        "sort_key": sort_key,
        "sort_choices": [(s.key, s.label) for s in plugin.config.sorts] + [NUMBER_SORT],
        "groupings": GROUPINGS,
        "show_choices": SHOW,
        "show": show,
        "grouping": grouping,
        "set_groups": pack_groups,
        "chosen_sets": chosen,
        "owned": owned,
        "can_edit": False,
        "list_url": f"{base}/list",
        "reset_url": base,
        "detail_base": f"{base}/",
        "can_print": bool(pool.images),
        # For the print list (print_list below), not the templates.
        "all_cards": cards,
        "first_printing": first_printing,
    }


@router.get("", response_class=HTMLResponse)
def viewer(request: Request, game_id: str):
    ctx = _rows(request, game_id)
    return templates.TemplateResponse(request, "viewer.html", ctx | {
        "config": ctx["plugin"].config, "crumb_game": game_id,
    })


@router.get("/list", response_class=HTMLResponse)
def card_list(request: Request, game_id: str, offset: int = 0):
    ctx = _rows(request, game_id, offset)
    response = templates.TemplateResponse(request, "_cards.html", ctx)
    if offset == 0:
        # Keep the filters in the address bar, so reload and back work.
        response.headers["HX-Push-Url"] = f"/games/{game_id}/cards?{ctx['query']}"
    return response


@router.get("/print-list")
def print_list(request: Request, game_id: str):
    """The filtered cards as rows for the proxy printer's list (its page adds
    them when opened from the viewer's "Print these cards" link). One row per
    card: its first printing among the chosen sets (else its first printing
    anywhere), as many copies as that pack has. Cards without an image are
    named in `no_image` instead, as /api/parse does."""
    from tcgnecro.web import _list_item   # web.py mounts this router
    ctx = _rows(request, game_id)
    picks = [(card, ctx["first_printing"](card)) for card in ctx["all_cards"]]
    conn = db.connect()
    try:
        cards = {}
        for _, (_, _, pack, cid) in picks:
            if pack and pack not in cards:
                cards[pack] = {r.card_id: (r, qty) for r, qty in pack_cards(conn, game_id, pack)}
        wanted = [cards[pack][cid] if pack and cid in cards[pack] else (CardRequest(card.title, card.id), 1)
                  for card, (_, _, pack, cid) in picks]
        printings = pick_printings(conn, game_id, [r for r, _ in wanted])
    finally:
        conn.close()
    items, no_image = [], []
    for (req, qty), printing in zip(wanted, printings):
        if printing is None:
            no_image.append(req.title)
        else:
            items.append(_list_item(req, printing, qty))
    return {"items": items, "no_image": no_image}


@router.get("/{card_id}", response_class=HTMLResponse)
def card_detail(request: Request, game_id: str, card_id: str):
    plugin, base = _game(game_id)
    conn = db.connect()
    try:
        pool = _viewer_pool(conn, game_id, plugin, base)
    finally:
        conn.close()
    plugin = ViewerPlugin(plugin)
    card = pool.get(card_id)
    if card is None:
        raise HTTPException(404, "No such card")
    return templates.TemplateResponse(request, "_detail.html", {
        "deck": _blank_deck(game_id), "card": card, "plugin": plugin, "pool": pool, "browse": True,
    })
