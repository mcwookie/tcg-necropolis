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
from dataclasses import dataclass

import json
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from markupsafe import Markup

from tcgnecro import db, ownership
from tcgnecro.auth import current_user, require_proxies
from tcgnecro.decklist import CardRequest, pack_cards, pick_printings
from tcgnecro.deckbuilder import filters
from tcgnecro.deckbuilder.model import Deck, DeckCard, Pool
from tcgnecro.deckbuilder.routes import _game, _owned, _run_query
from tcgnecro.games import display_rotation, get_game
from tcgnecro.templating import templates

router = APIRouter(prefix="/games/{game_id}/cards")

GROUPINGS = [("type", "Card type"), ("set", "Set"), ("encounter", "Encounter set")]
VIEWS = [("list", "List"), ("thumbs", "Thumbnails")]
PAGE_SIZE = 240   # entries per "Show more"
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
        card.back_rotate = display_rotation(game_id, raw, "back")
        extras[card.id] = card
    images, backs = dict(pool.images), dict(pool.backs)
    for r in conn.execute(
        "SELECT card_id, side, file_path FROM images WHERE game_id = ? ORDER BY has_bleed DESC",
        (game_id,),
    ):
        if r["card_id"] in extras:   # fronts for thumbnails; a card's own back, if it has one
            (images if r["side"] == "front" else backs)[r["card_id"]] = str(db.image_path(r["file_path"]))
    built = Pool({**pool.cards, **extras}, aliases=pool.aliases, images=images, backs=backs)
    with _lock:
        _cache[game_id] = (pool, built)
    return built


def is_extra(card: DeckCard) -> bool:
    return bool(card.get(EXTRA))


def quantity(card: DeckCard) -> int:
    """Copies of the card in its pack / encounter set (the catalog's count
    where it has one, as the proxy printer uses), else 1."""
    qty = card.raw.get("quantity")
    return qty if isinstance(qty, int) and qty > 0 else 1


def encounter(card: DeckCard) -> tuple[str, str, int | None] | None:
    """(code, name, position of the first copy) of the card's encounter set
    (Arkham) or card set (Marvel Champions), or None."""
    raw = card.raw
    code = raw.get("encounter_code") or raw.get("card_set_code")
    if not code:
        return None
    position = raw.get("encounter_position", raw.get("set_position"))
    return (code, raw.get("encounter_name") or raw.get("card_set_name") or code,
            position if isinstance(position, int) else None)


_totals: dict[str, tuple[Pool, dict[str, int]]] = {}


def _encounter_totals(game_id: str, pool: Pool) -> dict[str, int]:
    """Encounter set code -> cards in it, counting every copy (the "/7" of 3/7)."""
    with _lock:
        cached = _totals.get(game_id)
        if cached and cached[0] is pool:
            return cached[1]
    totals: dict[str, int] = {}
    for card in pool.cards.values():
        if enc := encounter(card):
            totals[enc[0]] = totals.get(enc[0], 0) + quantity(card)
    with _lock:
        _totals[game_id] = (pool, totals)
    return totals


@dataclass
class Group:
    """A heading of the viewer's list and its entries."""

    key: str
    label: str
    icon: str | None
    entries: list

    @property
    def count(self) -> int:
        return len(self.entries)


def _paginate(groups: list[Group], offset: int, size: int) -> tuple[list[Group], int | None]:
    """The groups of one page, and where the next page starts (None at the
    end). Pages hold whole groups, so a group is never split between pages
    (a page may run over `size` to finish one). `offset` counts entries."""
    page, seen, taken = [], 0, 0
    for group in groups:
        if seen >= offset:
            if taken >= size:
                return page, seen
            page.append(group)
            taken += group.count
        seen += group.count
    return page, None


@dataclass
class Entry:
    """One line (or thumbnail) of the viewer: a card, or one copy of it."""

    card: DeckCard
    copy: int                    # which copy, from 1
    copies: int
    pack: str                    # the printing shown: pack id ("" if none)...
    position: int | None         # ...and its number in that pack
    encounter: tuple | None      # encounter(card)
    encounter_total: int | None
    pack_icon: str | None = None       # icon names (tcgnecro/icons.py), if the game has them
    encounter_icon: str | None = None
    pack_label: str = ""               # pack_label(): the pack's name, maybe with its campaign

    @property
    def id(self) -> str:
        return self.card.id

    @property
    def enc_position(self) -> int | None:
        """This copy's number in its encounter set (copies run on: 6, 7, 8)."""
        start = self.encounter[2] if self.encounter else None
        return None if start is None else start + self.copy - 1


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
        per = self._plugin.icon("per_investigator", "per investigator")

        def num(key, per_key=None):
            value = raw.get(key)
            if value is None:
                return ""
            value = "X" if value == -2 else str(value)   # ArkhamDB writes X as -2
            return value + (per if per_key and raw.get(per_key) else "")

        fields = [
            ("Type", card.get("kind", "").replace("_", " ").title()),
            ("Traits", raw.get("traits") or ""),
            # Scenario card numbers (Arkham's field names), where the card has them.
            ("Fight / Health / Evade", Markup(" / ").join(x for x in (num("enemy_fight"), num("health", "health_per_investigator"),
                                                              num("enemy_evade")) if x)
             if raw.get("enemy_fight") is not None or raw.get("enemy_evade") is not None else ""),
            ("Damage / Horror", f"{raw['enemy_damage']} / {raw.get('enemy_horror', 0)}"
             if raw.get("enemy_damage") is not None else ""),
            ("Shroud", num("shroud")),
            ("Clues", num("clues") + (per if raw.get("clues") and not raw.get("clues_fixed") else "")),
            ("Doom", num("doom")),
            ("Victory", num("victory")),
            ("Code", card.id),
        ]
        return [(k, v) for k, v in fields if v]


NUMBER_SORT = ("number", "Set, then number")   # added to the game's sorts here (and the default)


def _blank_deck(game_id: str) -> Deck:
    """Stands in for a deck where plugin hooks and templates expect one."""
    return Deck(id="", game=game_id, name="")


def pack_label(name: str, group: str | None, encounter_name: str | None) -> str:
    """A pack's name as shown beside a card. A pack that shares its name with
    the card's encounter set (Arkham's mythos packs: The Boundary Beyond) gets
    its campaign's name in front, so the line doesn't read as a mistake."""
    if encounter_name and group and name.casefold() == encounter_name.casefold() and group != name:
        return f"{group}: {name}"
    return name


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
    pack_cycle = {p["id"]: p["group_order"] for _, packs in pack_groups for p in packs}
    pack_group = {p["id"]: group for group, packs in pack_groups for p in packs}
    module = get_game(game_id)
    find_pack_icon = getattr(module, "pack_icon", None) or (lambda pack, cycle, name=None: None)
    find_enc_icon = getattr(module, "encounter_icon", None) or (lambda code, name: None)
    chosen = [p for p in dict.fromkeys(params.getlist("set")) if p in pack_names]
    grouping = params.get("group") if params.get("group") in dict(GROUPINGS) else GROUPINGS[0][0]
    enc_totals = _encounter_totals(game_id, pool)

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

    # Set number (set, then number in it) is the default sort.
    sorts = [NUMBER_SORT[0]] + [s.key for s in plugin.config.sorts]
    sort_key = params.get("sort") if params.get("sort") in sorts else NUMBER_SORT[0]
    if sort_key == NUMBER_SORT[0]:
        cards = filters.sort(cards, plugin.config, None)   # ties broken by the game's default sort
        cards.sort(key=lambda c: first_printing(c)[:2])
    else:
        cards = filters.sort(cards, plugin.config, sort_key)

    # One entry per copy (a pack's or encounter set's duplicates), or per card.
    every_copy = params.get("copies") != "one"
    entries = []
    for card in cards:
        _, position, pack, _ = first_printing(card)
        enc = encounter(card)
        n = quantity(card) if every_copy else 1
        icons = (find_pack_icon(pack, pack_cycle.get(pack), pack_names.get(pack)) if pack else None,
                 find_enc_icon(enc[0], enc[1]) if enc else None)
        label = pack_label(pack_names.get(pack, pack), pack_group.get(pack), enc[1] if enc else None) if pack else ""
        entries += [Entry(card, k, n, pack, position if pack else None, enc,
                          enc_totals.get(enc[0]) if enc else None, *icons, label) for k in range(1, n + 1)]

    if grouping == "set":
        group_of = {c.id: first_printing(c)[2] for c in cards}
        rank = lambda g: pack_order.get(g, len(pack_order))
        label = lambda g: pack_names.get(g, "No set")
        group_icon = lambda g: find_pack_icon(g, pack_cycle.get(g), pack_names.get(g)) if g else None
    elif grouping == "encounter":
        group_of = {c.id: (encounter(c) or ("",))[0] for c in cards}
        first_seen: dict[str, tuple] = {}
        for c in cards:   # sets in the order their first card is printed
            g = group_of[c.id]
            first_seen[g] = min(first_seen.get(g, (len(pack_order) + 1,)), first_printing(c)[:2])
        rank = lambda g: (g == "", first_seen.get(g, ()))
        names = {g: enc[1] for c in cards if (enc := encounter(c)) for g in [enc[0]]}
        label = lambda g: names.get(g) or ("No encounter set" if game_has_encounters else "No set")
        group_icon = lambda g: find_enc_icon(g, names.get(g)) if g else None
    else:
        group_of = {c.id: view.group_of(c) for c in cards}
        known = {g.value for g in plugin.config.groups}
        rank = plugin.config.group_order
        label = lambda g: plugin.config.group_label(g) if g in known else g.replace("_", " ").title()
        group_icon = lambda g: None
    game_has_encounters = bool(enc_totals)

    def within(e: "Entry"):
        """Encounter sets read in their own order (1/7, 2/7...)."""
        if grouping == "encounter" and sort_key == NUMBER_SORT[0] and e.enc_position is not None:
            return e.enc_position
        return 0
    entries.sort(key=lambda e: (rank(group_of[e.id]), group_of[e.id], within(e)))
    groups: list[Group] = []
    for e in entries:
        key = group_of[e.id]
        if not groups or groups[-1].key != key:
            groups.append(Group(key, label(key), group_icon(key), []))
        groups[-1].entries.append(e)
    page, next_offset = _paginate(groups, offset, PAGE_SIZE)
    layout = params.get("view") if params.get("view") in dict(VIEWS) else VIEWS[0][0]
    qs = (filters.query_string(plugin.config, values) + [("set", p) for p in chosen]
          + ([("show", show)] if show != SHOW[0][0] else [])
          + ([("query", query_text)] if query_text else [])
          + ([("sort", sort_key)] if sort_key != NUMBER_SORT[0] else [])
          + ([("group", grouping)] if grouping != GROUPINGS[0][0] else [])
          + ([("copies", "one")] if not every_copy else [])
          + ([("view", layout)] if layout != VIEWS[0][0] else []))
    base = f"/games/{game_id}/cards"
    return {
        "browse": True,
        "deck": deck,
        "plugin": view,
        "pool": pool,
        "page_groups": page,
        "total": len(entries),
        "offset": offset,
        "next_offset": next_offset,
        "game_id": game_id,
        "query": urlencode(qs),
        "values": values,
        "query_text": query_text,
        "query_error": query_error,
        "section": "main",
        "sections": [],
        "sort_key": sort_key,
        "sort_choices": [NUMBER_SORT] + [(s.key, s.label) for s in plugin.config.sorts],
        "groupings": GROUPINGS if game_has_encounters else [g for g in GROUPINGS if g[0] != "encounter"],
        "grouping": grouping,
        "show_choices": SHOW,
        "show": show,
        "views": VIEWS,
        "layout": layout,
        "every_copy": every_copy,
        "set_groups": pack_groups,
        "chosen_sets": chosen,
        "pack_names": pack_names,
        "owned": owned,
        "can_edit": False,
        "list_url": f"{base}/list",
        "reset_url": base,
        "detail_base": f"{base}/",
        "can_print": bool(pool.images) and current_user(request).can_proxy,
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
    response = templates.TemplateResponse(request, "_viewer_cards.html", ctx)
    if offset == 0:
        # Keep the filters in the address bar, so reload and back work.
        response.headers["HX-Push-Url"] = f"/games/{game_id}/cards?{ctx['query']}"
    return response


@router.get("/print-list", dependencies=[Depends(require_proxies)])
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
def card_detail(request: Request, game_id: str, card_id: str, copy: int = 1):
    """The card's details. ?copy= is which copy was clicked, for its place in
    its encounter set (copies run on: 2/7, 3/7, 4/7)."""
    plugin, base = _game(game_id)
    conn = db.connect()
    try:
        pool = _viewer_pool(conn, game_id, plugin, base)
        pack_groups, pack_names = _packs(conn, game_id)
        versions = _versions(conn, game_id, pool)
    finally:
        conn.close()
    view = ViewerPlugin(plugin)
    card = pool.get(card_id)
    if card is None:
        raise HTTPException(404, "No such card")
    module = get_game(game_id)
    find_pack_icon = getattr(module, "pack_icon", None) or (lambda pack, cycle, name=None: None)
    find_enc_icon = getattr(module, "encounter_icon", None) or (lambda code, name: None)
    order = {pid: i for i, pid in enumerate(pack_names)}
    cycle = {p["id"]: p["group_order"] for _, packs in pack_groups for p in packs}
    group = {p["id"]: g for g, packs in pack_groups for p in packs}
    enc = encounter(card)
    printings = sorted((order[p], pos, p) for p, pos, _ in versions.get(card.id, ()) if p in order)
    # Where the card is: its set and number (the first printing; reprints too),
    # and its place in its encounter set.
    places = [("Set", pack_label(pack_names[p], group.get(p), enc[1] if enc else None), f"#{pos}", find_pack_icon(p, cycle.get(p), pack_names[p]))
              for i, (_, pos, p) in enumerate(printings) if i < 3]
    if enc:
        total = _encounter_totals(game_id, pool).get(enc[0])
        copies = quantity(card)
        n = None if enc[2] is None else enc[2] + max(0, min(copy, copies) - 1)
        places.append(("Encounter set", enc[1], f"{n}/{total}" if n is not None else "", find_enc_icon(enc[0], enc[1])))
    return templates.TemplateResponse(request, "_detail.html", {
        "deck": _blank_deck(game_id), "card": card, "plugin": view, "pool": pool, "browse": True,
        "places": places, "game_id": game_id,
    })
