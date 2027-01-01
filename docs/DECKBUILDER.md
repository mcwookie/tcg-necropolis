# Deck builder: how it works

The deck builder is a game-agnostic core (`tcgnecro/deckbuilder/`) plus one plugin per
game (`tcgnecro/games/<id>/deckbuilder.py` + `deckbuilder.toml`). The core handles
everything that is the same for every game. Each game describes:

- **in TOML:** what can be filtered and the filter defaults, colors, groupings,
  sort orders, and how card-text icons look
- **in Python:** which cards can be in a deck, what makes a deck legal, how the deck
  is started, and how decks are imported

Arkham Horror (`ahlcg`) is the first and so far only plugin.

## Data flow

```
ArkhamDB API ──► data/cache/ahlcg/*.json ──► games/ahlcg load_catalog()
                                                   │  Card(id, title, back_group, attrs=raw card)
                                                   ▼
                                          index.db  cards.attrs (JSON)
                                                   │
                         registry.pool() ◄─────────┘  rebuilt when the catalog or images change
                                │  plugin.build_pool(): DeckCard per deckable card + aliases
                                ▼                     + a thumbnail per card from `images`
            filters.apply(plugin, values, deck, pool) ──► card list
            plugin.validate(deck, pool)               ──► problems
            store.update(deck_id, change)             ──► data/decks/{id}.json
```

- **Card data** comes from the same catalog the proxy printer uses. Each `Card` carries
  `attrs`, the game's full card record, stored as JSON in `index.db`. Proxy printing
  ignores it.
- **The pool** is the set of cards that can go in decks, built by the plugin and cached
  in memory per game. It is rebuilt automatically when `tcgnecro catalog` reloads the
  game or `tcgnecro reindex` changes its images, even while the server is running.
- **Filtering runs in Python** over the pool (about 1,750 cards for Arkham, roughly 15 ms).
  That lets the "legal for my investigator" filter call the rules engine directly,
  instead of translating rules into SQL.
- **Card images are shown upright.** `registry.pool` sets each `DeckCard.rotate` from the
  game's `display_rotation` rule. Templates pass it to `thumb_url` / `image_url`, and the
  server returns turned images (cached in `data/thumbs/`).
- **Decks are JSON files**, not database rows. They're user data: they survive deleting
  `index.db`, they're easy to back up, and they're readable without the app.

## Code map

| File | Role |
|---|---|
| `deckbuilder/model.py` | `Deck`, `DeckCard`, `Pool`, `Problem`, `Stat`, `Selection`, `Action` |
| `deckbuilder/config.py` | Pydantic models for `deckbuilder.toml` |
| `deckbuilder/plugin.py` | `DeckbuilderPlugin` base class and its default behavior |
| `deckbuilder/registry.py` | Discovers plugins, caches pools |
| `deckbuilder/filters.py` | Parses filter query params, applies filters and sorts |
| `deckbuilder/buildql.py` | The Query box's language (BuildQL), run after the filters ([BUILDQL.md](BUILDQL.md)) |
| `deckbuilder/markup.py` | Card text → safe HTML (escape, allow-list, `[icons]`, `[[Traits]]`) |
| `deckbuilder/store.py` | Deck JSON files: load/save/update/list/delete |
| `deckbuilder/routes.py` | FastAPI routes under `/decks`: the read-only deck page (`/decks/{id}`) and the builder (`/decks/{id}/edit`) |
| `art.py` (in `tcgnecro/`) | Card art crops beside card names: cut a per-type box out of the scan, cache it, `art-sheet` for tuning |
| `deckbuilder/stats.py` | The deck page's Statistics (counts the main deck for each `[[charts]]` entry) and Draw odds (`[draws]`) |
| `deckbuilder/viewer.py` | The card viewer, `/games/{game}/cards`: the card list and filters with no deck (below) |
| `deckbuilder/simulate.py` | Deck simulation, game-agnostic part: settings form, report types, band chart ([SIMULATOR.md](SIMULATOR.md)) |
| `deckbuilder/effects/` | Card effects engine, game-agnostic: expressions, entry compiling and checking, running effect lists, table loading (below) |
| `deckbuilder/templates/` | Jinja templates; `_*.html` are HTMX fragments |
| `static/app.css`, `static/htmx.min.js` | Styles; htmx 2.0.4 vendored, so no CDN is needed |

## The plugin API

Subclass `DeckbuilderPlugin` and create one instance named `PLUGIN`:

```python
PLUGIN = MyGamePlugin("mygame", Path(__file__).with_name("deckbuilder.toml"))
```

Only `build_card` is required. Every other hook has a default that gives a plain
"any cards, up to N copies" builder, so a game can start minimal.

| Hook | Default | Purpose |
|---|---|---|
| `build_card(id, title, raw) -> DeckCard \| None` | **required** | Map one catalog card to a DeckCard, or None if it can never be in a deck. Fill `attrs` with the keys your TOML refers to |
| `build_pool(rows) -> Pool` | calls `build_card` for each row | Override to add `pool.aliases` (e.g. reprint code → original) |
| `deck_pool(deck, pool) -> Pool` | the pool | The pool as one deck sees it, when deck choices change cards (Arkham taboo lists). Routes call it per request; must be cheap and idempotent |
| `identities(pool)` | `[]` | Cards a deck is built around (investigators, heroes...) |
| `start_deck(deck, pool)` | nothing | Called once on creation: add required cards, default choices |
| `selections(deck, pool) -> [Selection]` | `[]` | Choices shown as dropdowns; stored in `deck.meta[key]`. Set `proxies=True` on one that only affects printing, to hide it from people who can't print proxies |
| `is_legal(card, deck, pool)` | `True` | Drives the "legal" toggle filter; ignore per-option limits here |
| `toggle_filter(key, card, deck, pool)` | `"legal"` → `is_legal` | Meaning of each `type = "toggle"` filter |
| `max_copies(card, deck)` | `attrs.deck_limit` or `default_copies` | Caps the + button |
| `validate(deck, pool) -> [Problem]` | unknown cards, copy limits | Everything wrong with the deck |
| `stats(deck, pool) -> [Stat]` | card count | Summary figures in the deck panel |
| `draw_deck(deck, pool) -> [(card, copies, redrawn)]` | the main part, nothing redrawn | Cards shuffled into the draw deck, for Draw odds; `redrawn` marks cards set aside and replaced if they come up in the opening hand (Arkham weaknesses). Arkham leaves out permanents; Marvel Champions keeps only player cards |
| `hand_size(deck, pool)` | `[draws] hand` | Opening hand size for Draw odds (Marvel Champions: the hero's hand size) |
| `actions(deck, pool)` / `run_action(key, deck, pool)` | none | Extra buttons, e.g. "Draw random basic weakness" |
| `group_of(card)` | `attrs[group_field]` | Deck list heading |
| `built_around(deck, pool)` | the identity's name | What deck lists show in "Built around" (LOTR: the heroes) |
| `row_color`, `subtitle`, `badges` | from TOML | Card row appearance |
| `render_text(text)` | `markup.render` with TOML icons | Card text HTML |
| `detail_fields(card)` | `[]` | (label, value) rows in the card dialog |
| `related_cards(card, pool)` / `related_label()` | `[]` / "Comes with" | Cards shown with this one on hover and in its dialog (SWLCG: a set's command cards) |
| `import_deck(source, pool) -> Deck` | not supported | Build a deck from a URL or text (one-off copy) |
| `sync_link(source) -> dict \| None` | `None` | If an import URL can be kept in sync, the link to store (provider, kind, remote_id) |
| `fetch_remote(link, pool) -> RemoteDeck` | not supported | The newest version of a linked deck, following the site's upgrade chain |
| `print_list(deck)` | identity + slots | What "Print proxies" prints |
| `sections() -> [Section]` | `[]` | Parts of a deck besides the main one (MECCG's location deck, sideboard, pool). See "Deck sections" below |
| `main_label()` | `"Deck"` | Name of the main part when there are sections |
| `allowed_in(card, section)` | `True` | Whether a card can go in a part at all (`MAIN` is the main part) |
| `section_limit(card, deck, section)` | `max_copies` less copies in the other parts | Caps the + button in one part |
| `sim_settings(deck, pool) -> [SimSetting]` | `[]` (no simulator) | Fields for the deck's Simulate page; non-empty adds a **Simulate** button. See [SIMULATOR.md](SIMULATOR.md) |
| `simulate(deck, pool, values) -> SimReport` | not supported | Play the deck many times with those settings; the page renders the report |

### Deck sections

Most games build one deck. A game whose decks have several parts lists the extra parts
in `sections()`; the main part stays `deck.slots` and is called `main_label()`, and each
extra part is `deck.sections[key]` (`Deck.count(id, section)`, `set_count(id, qty,
section)`, `total(section)`, `all_counts()`; `model.MAIN` names the main part).

On the page, an **Add to** choice appears above the filters; the card list's + and −
change that part, and the deck panel lists each part under its own heading with its own
controls. The +/− route takes `?section=` (and `?list_section=`, the part the list shows,
so its controls refresh correctly). The plugin decides what goes where (`allowed_in`),
the per-part limits (`section_limit`), and what prints (`print_list`).

Rules for plugins:

- Keep no per-deck state on the plugin. Everything comes in through `deck` and `pool`.
- Mutate decks only inside `start_deck` / `run_action` (the routes save the result), or
  in import.
- `DeckCard.raw` is the untouched source record. `DeckCard.attrs` is the normalized view
  that filters, sorts and the templates read.

## Config reference (`deckbuilder.toml`)

Top-level keys:

| Key | Default | Meaning |
|---|---|---|
| `identity_label` | `"Identity"` | What the deck is built around: "Investigator", "Hero"... |
| `identity_required` | `true` | Whether a deck must have one |
| `default_copies` | `3` | Copy limit when a card has no `deck_limit` |
| `color_field` | none | `attrs` key whose value picks a row color from `[colors]` (lists use their first value) |
| `subtitle_field` | none | `attrs` key shown under each card name |
| `group_field` | `"kind"` | `attrs` key the deck list is grouped by |
| `page_size` | `0` | `0` lists every matching card at once (grouped by type). A number pages the list, with "Show more" |

Tables:

```toml
[colors]                 # value of color_field -> CSS color
guardian = "#2b80c5"

[[badges]]               # small figures at the right of each row, in order
field = "cost"           # attrs key; hidden when empty
title = "Cost"           # tooltip
format = "{}"            # Python format string

[[groups]]               # deck list headings, in this order; unlisted values go last
value = "asset"
label = "Assets"

[[filters]]              # the filter panel, top to bottom
key = "faction"          # query parameter name; must be unique
label = "Class"
type = "multiselect"     # multiselect | range | text | toggle
field = "factions"       # attrs key (value or list)
default = []             # used until the user changes a filter
options = [ { value = "guardian", label = "Guardian", color = "#2b80c5" } ]

[[filters]]
key = "level"
type = "range"           # card passes if min <= attrs[field] <= max
field = "xp"
min = 0
max = 5
default = [0, 5]
none_passes = true       # cards with no value pass

[[filters]]
key = "q"
type = "text"            # every word must appear in one of `fields`
fields = ["name", "traits", "text"]
help = "placeholder text"

[[filters]]
key = "legal"
type = "toggle"          # meaning comes from plugin.toggle_filter(key, ...)
default = true

[[sorts]]                # the first is the default
key = "class"
label = "Class, name"
fields = ["faction", "name"]   # prefix "-" for descending

[icons]                  # [token] in card text -> badge
action = { label = "➤", title = "Action", css = "extra-class" }
```

**Ownership:** a toggle filter with `key = "owned"` is handled by the core, not the plugin.
It keeps only cards the signed-in profile owns (from the Collection page; see
`tcgnecro/ownership.py`). It does nothing until a collection has been saved for the game,
and then it starts switched on regardless of `default`. Add it to any game's TOML to get
"Only cards I own". Ownership is computed from card *versions*, so cards reprinted in a
pack the profile owns count, and reprint codes resolve through `pool.aliases`.

**Charts:** each `[[charts]]` entry is one chart in the Statistics section of the
deck page (`deckbuilder/stats.py`, drawn by `_deck_stats.html` as plain HTML). Charts
count copies in the deck's main part (`deck.slots`); one with nothing to count is left
out.

```toml
[[charts]]
title = "Skill icons"
field = "skills"         # attrs key; a list counts each item ("two willpower" counts twice)
type = "bars"            # "bars" (default): a bar per value; "curve": a column per whole number, with the average
split = "."              # a string holding several values ("Item. Weapon.")
order = ["willpower", "intellect"]   # values shown first, in this order; the rest by count
skip = ["mythos"]        # values left out
labels = { wild = "Wild" }  # otherwise: group label, a filter option's label for the same field, or the value
colors = true            # color bars from [colors]
icons = true             # draw the game's icon (static/icons/<game>/<slug>.svg) beside each label
limit = 12               # bars: show this many, and say how many more there are
max = 6                  # curve: the last column holds this and above ("6+")
help = "Shown under the chart"
```

**Draw odds:** a `[draws]` table adds a Draw odds section under Statistics
(`stats.draw_odds`, drawn by `_deck_odds.html`). For each value of the chosen
charts it shows how many copies have that value (a card counts once, however many
icons it has) and the chance of at least one of them in the opening hand and by a
chosen turn. The figures are hypergeometric: the opening hand comes from the cards
that stay in it, the cards `draw_deck` marks as redrawn are shuffled back afterwards,
and later draws come from everything left. Mulligans and extra draws are not counted.
The page's turn stepper recomputes the last column in the browser with the same
formula (`stats.chance`).

```toml
[draws]
hand = 5          # opening hand, unless the plugin's hand_size says otherwise
per_turn = 1      # cards drawn each turn after the first; 0: the stepper counts cards drawn instead of turns
default = 3       # the turn (or number of cards) shown at first
charts = ["Card types", "Cost", "Skill icons", "Slots", "Traits"]   # chart titles; empty: every chart
help = "Shown under the heading"
```

Arkham, Marvel Champions, MECCG and LOTR have `[draws]`. Star Wars LCG (decks are objective
sets, and the draw deck is their command cards) and City of Heroes don't yet.

Curves leave out values that aren't whole numbers of 0 or more (no cost, ArkhamDB's
X cost of -2) and say how many cards that was.

**Card art:** the `[art]` table says where the illustration sits on each kind of card,
so card rows can show a small crop of it beside the name (`tcgnecro/art.py`). Without
`[art]` a game shows no art.

```toml
[art]
field = "type_code"      # attrs key (then raw data key) whose value picks the box; default "kind"
default = [0.08, 0.08, 0.84, 0.36]   # for values not listed; leave out for no art on those

[art.boxes]              # value -> [x, y, width, height]
asset = [0.10, 0.11, 0.80, 0.36]

[art.landscape]          # boxes for landscape cards of a value (Arkham investigators)
investigator = [0.0, 0.12, 0.45, 0.62]

[art.cards]              # card id -> box, for odd ones out
"01001" = [0.05, 0.1, 0.4, 0.6]
```

Boxes are fractions of the card as a player sees it: upright (after
`display_rotation`) and without bleed (`.bleed` scans are trimmed first), so they hold
at any scan size. A custom card can carry its own `art_box` in its JSON. The crop is
scaled to cover 120×80 pixels (3:2, shown at half that), trimming the box's longer
side around its centre, and served by `GET /art/<collection path>?b=x,y,w,h&r=<rotation>`.
Crops are cached as WebP in `data/thumbs/art/`, keyed by scan, modification time,
rotation and box, so re-tuning a box or replacing a scan makes fresh ones.

To tune the boxes, render sample cards with their boxes outlined and the crop beside
each: `tcgnecro art-sheet ahlcg --out sheet.png` (`--kind asset` for one kind,
`--box asset=0.1,0.1,0.8,0.35` to try a box without editing the TOML, `--seed 2` for
other samples, `--per 6` for more).

**Queries:** the `[query]` table names the fields the Query box understands (BuildQL).
Its format is in [BUILDQL.md](BUILDQL.md#for-maintainers). Without it, every key of the
cards' `attrs` and raw data still works by its own name.

How filters reach the server: the form sends each filter as query parameters (`faction=a&faction=b`,
`level_min=0&level_max=2`, `q=text`, `legal=1`) plus `f=1`, and the Query box as `query=...`. Without `f=1` (first load,
"Reset filters") the TOML defaults apply. With it, an unchecked box means off.

## Deck file format

`data/decks/{id}.json`:

```json
{
  "format": 5,
  "id": "0d9269855fcb",
  "game": "ahlcg",
  "name": "Zoey - Dunwich",
  "identity": "02001",
  "slots": {"01020": 2, "02006": 1},
  "side_slots": {},
  "sections": {},
  "meta": {"faction_selected": "seeker", "taboo_id": 8},
  "notes": "",
  "source": "https://arkhamdb.com/decklist/view/55482/x",
  "owner": "3f2a9c41d0be",
  "visibility": "private",
  "archived": null,
  "sync": {"provider": "arkhamdb", "provider_name": "ArkhamDB", "kind": "deck",
           "remote_id": "6380828", "url": "https://arkhamdb.com/deck/view/6380828",
           "version": "0.1", "remote_updated": "2026-10-11T22:23:21+00:00",
           "fingerprint": "…", "synced_name": "Nathaniel Cho for Path to Carcosa",
           "status": "ok", "message": "", "last_checked": "…", "last_synced": "…"},
  "created": "2026-10-11T01:50:00+00:00",
  "updated": "2026-10-11T01:52:13+00:00"
}
```

`sections` holds the extra parts of a deck for games that have them (format 4; MECCG:
`{"location": {...}, "sideboard": {...}, "pool": {...}}`); older decks load with none.
`owner` is a profile id from `data/users.json`, and `visibility` is `private` or `shared`
(see [ACCOUNTS.md](ACCOUNTS.md)). Format-1 decks, saved before profiles existed, have
neither field and load as unowned and private. `archived` (format 5) is the time the owner
archived the deck, or `null`; archived decks are hidden from deck lists but otherwise
work as normal. Copies always start unarchived.

Card ids are the game's catalog ids (ArkhamDB codes for Arkham). `meta` keys for Arkham
match ArkhamDB's (`faction_selected`, `faction_1`/`faction_2`, `option_selected`,
`deck_size_selected`), so imported choices carry over.

If the layout ever changes, bump `DECK_FORMAT` in `model.py` and teach `Deck.from_json` to
read the old layout. The app refuses to load decks written by a newer version, rather
than silently dropping fields.

## How the page updates (HTMX)

`GET /decks/{id}` is the read-only deck page (`deck.html`): the deck panel and its
statistics. `GET /decks/{id}/edit` is the builder (`builder.html`); it sends anyone
but the owner back to the deck page, and new decks open in it. Both use the same deck
panel (`_deck.html`), with `editing` true only in the builder. On the deck page the
panel sends an `X-Deck-View` header with its requests (notes, sync), so the panel that
comes back stays read-only.

| User action | Request | Response |
|---|---|---|
| Change any filter | `GET /decks/{id}/cards?...` | the card list; `HX-Push-Url` puts the filters in the address bar |
| +/− | `POST /decks/{id}/slots/{card}?delta=±1` | the deck panel, plus that card's list control (out-of-band) |
| Rename, notes, choices | `POST /decks/{id}/meta` | the deck panel; a choice change also sends `HX-Trigger: filtersChanged`, so the list re-checks legality |
| Action button | `POST /decks/{id}/action/{key}` | the deck panel with a message |
| Click a card name or the identity | `GET /decks/{id}/card/{card}` | card detail, opened in a `<dialog>`; shows the card's own back too (`Pool.backs`) |

`registry.pool` fills `Pool.images` (a front image per card) and `Pool.backs` (the
card's own `~back` image, when it has one; generic backs aren't listed), and sets each
card's `rotate` and `back_rotate` from the game's `display_rotation`. The identity in
the deck panel carries `data-sides` (`side_thumbs()` in `templating.py`) so hovering it
shows both faces.

The card viewer (`deckbuilder/viewer.py`) reuses the same pieces without a deck. Its
filter form (`_filters.html`, shared with the builder) fetches
`GET /games/{game}/cards/list?...`, and card names open `GET /games/{game}/cards/{card}`.
Templates know they are in the viewer by `browse`: card rows have no +/− control, and the
details leave out deck legality. A blank `Deck` stands in wherever plugin hooks expect
one. Toggle filters other than `owned` need a deck and are dropped. The viewer adds
`set=<pack id>` (repeatable; matched through `card_versions`, like ownership),
`group=set`, and a `number` sort (set number). It also lists catalog cards the
plugin's `build_card` left out (encounter cards...): `viewer._viewer_pool` adds them as
plain `DeckCard`s (attrs are the raw data plus `kind`, their type), and
`viewer.ViewerPlugin` wraps the plugin so those cards get plain display instead of the
game's hooks, which expect the plugin's own attrs. `show=deck|other` picks one kind.
On the first visit the checkbox filters start empty rather than at the TOML defaults.
The list is made of `viewer.Entry` rows, one per copy (the card's `quantity`) unless
`copies=one`, each with the printing shown and its encounter set position
(`encounter_code`/`encounter_position` in Arkham data, `card_set_code`/`set_position` in
Marvel's). The viewer renders them with its own fragment, `_viewer_cards.html`
(`view=list|thumbs`), about 240 to a page; pages end only between groups (`viewer._paginate`), and each group is a `<details>` block that CSS columns never split. The viewer pool carries `backs` like the deck
builder's, so double-sided cards show both faces. Its "Print these cards" link opens
`/proxies?game=<game>&cards=<the viewer's filters>`; the Proxies page then fetches
`GET /games/{game}/cards/print-list?<filters>` (rows shaped like the pack picker's) and
adds them to its list.

Every route loads its deck through `_load(request, deck_id, edit=...)`, which applies
the ownership rules. A deck you can't see returns 404, and editing one you can only view
returns 403. When viewing someone else's shared deck, the builder renders a read-only
layout (the template variable `can_edit`).

All edits go through `store.update()`, which loads, modifies and saves under a lock. Each
edit is small and applied to the latest saved state, so two tabs on the same deck don't
overwrite each other's work. The page doesn't live-update across tabs, though; reload to
see changes made elsewhere.

## Deck sync (`deckbuilder/sync.py`)

Imports are linked to their source when the plugin's `sync_link` recognizes it, and
`sync_deck` keeps them up to date, one-way, from the site:

- **Rule 1: site changes are applied.** `fetch_remote` returns the newest version (a
  `RemoteDeck`). ArkhamDB makes a new deck per upgrade, linked by `next_deck`, and the
  plugin follows that chain. arkham.build's shared decks (`api.arkham.build`, same deck
  format) work the same way, except that an upgrade that can't be read ends the chain
  instead of failing; its URLs with an all-digit id are ArkhamDB decks and are fetched from
  ArkhamDB. The local deck is updated in place: same id, owner, sharing
  and notes.
- **Rule 2: local edits are never silently overwritten.** `sync.fingerprint` is a hash of
  the deck's identity, slots, side slots and meta as last synced. If the deck no longer
  matches it, an unforced sync records `status: "local-changes"` and leaves the deck
  alone; `force=True` replaces it.
- **Rule 3: the name follows the site** unless the deck was renamed here
  (`synced_name`).
- **Errors are recorded, not raised:** private or deleted decks and network failures set
  `status: "error"` with a message, and the deck keeps its last synced version.

Syncs run from the deck page (`POST /decks/{id}/sync`, `?force=1`), `tcgnecro decks
sync`, and a background task in the web server (`sync_all` every
`TCGNECRO_SYNC_MINUTES`, default 60, first run two minutes after start-up). The
background task skips decks with local changes.

Format-2 decks load with `sync: null`. Decks imported before sync existed show a
"Keep in sync" button (`sync.can_link`), which links them on the first sync.

## The Arkham rules engine (`games/ahlcg/deckbuilder.py`)

Arkham's deckbuilding rules are data on each investigator (`deck_options`,
`deck_requirements`). The plugin interprets that data the way ArkhamDB does, so new
investigators work without code changes.

1. **Exempt cards** are always allowed and don't count toward deck size: weaknesses,
   story cards from campaigns, the investigator's required signature cards (and their alternates), and cards
   restricted to this investigator.
2. **Each other copy** is offered to the deck options in order. The first option the
   card meets claims it. If that option's `limit` is used up, the next matching option
   is tried. A matching `not: true` option makes the card illegal. A copy that nothing
   claims is illegal. Order matters, and real data relies on it: parallel Rex Murphy
   allows Cursed cards before banning Fortune/Blessed.
3. **Separately checked:**
   - deck size, where permanents don't count, plus or minus the cards that change it
   - copy limits by English title across all levels (`deck_limit`, default 2)
   - required cards present
   - `atleast` rules ("7 cards from 3 classes")
   - random basic weaknesses (a warning, with a button to draw one)

Option criteria supported: `faction`, `faction_select`, `option_select`,
`deck_size_select`, `level`, `type`, `trait`, `slot`, `uses`, `text` (regex), `tag`,
`permanent`, `not`, `limit`, `atleast`, `ignore_match`.

**Cards in the deck that change deckbuilding:**

- Encoded as data: On Your Own carries its own `deck_options`, which are applied ahead
  of the investigator's.
- Text only, listed in `DECKBUILDING_CARDS`:

  | Card | Effect handled |
  |---|---|
  | Versatile | +5 deck size, plus one off-class level 0 card |
  | Ancestral Knowledge | +5 deck size, needs 10 skills |
  | Underworld Support | −5 deck size, 1 copy per title |
  | Forced Learning | +15 deck size |
  | Underworld Market | +10 deck size, needs 10 Illicit cards |

**Pool rules:**

- Scenario cards (encounter sets), bonded cards and reprints are excluded. The exception
  is encounter-set cards that a campaign puts into your deck: story weaknesses (The Man in
  the Pallid Mask) become kind `weakness`, and story assets, events and skills (Lita
  Chantler) become kind `story`. Both sit outside deckbuilding rules and deck size, and
  random weakness draws skip them.
- Reprint codes become aliases of the original (`duplicate_of_code`), so a deck listing
  `01520` (Revised Core Machete) lands on `01020`.
- ArkhamDB's `01000` "Random Basic Weakness" placeholder is dropped on import.

**XP:** exceptional cards cost double. Myriad cards are paid for once per title. A taboo
chain (unchain) is added to (taken from) the card's level first, never going below 0, then
exceptional doubling applies.

**Taboo lists:** `meta.taboo_id` is ArkhamDB's list id (an int from imports, a string from
the picker, `""` for none). The plugin overrides `deck_pool(deck, pool)` to return a
`TabooPool`: the game's pool with each listed card copied and the list's entry merged
into its `raw` (`deck_limit`, `exceptional`, `deck_options`, `deck_requirements`,
`replacement_text` as the text) plus `taboo_xp` and `taboo_text`, and `attrs.taboo` set for
the row badge. Every rule reads that view, so investigator deckbuilding changes (Mandy
Thompson) and new copy limits work without special cases. Details:

- The level that deck options check stays the printed one; chains only change XP.
- `deck_limit: 0` is forbidden: illegal, `+` is disabled, and validation says so once
  (instead of "isn't allowed" and a copy-limit error).
- Gaining Exceptional also sets the copy limit to 1 when the entry doesn't give one
  (the rules' limit for exceptional cards, which ArkhamDB's card data bakes into
  `deck_limit`).
- Changes to customizable cards (`customization_options`) aren't applied; the entry's
  text is shown.
- Views are cached per list and rebuilt when the pool or `taboos.json` changes. The web
  routes call `deck_pool` once per request; the base plugin's version returns the pool
  unchanged, so other games are unaffected.

**Checked against real data:** five published ArkhamDB decklists import and validate
legal (Zoey, Ursula, Lucius, Jenny with Underworld Support, Joe Diamond with 40 cards).
Not yet handled: customizable upgrades (and taboo changes to them), parallel investigator
front/back choices. See [ROADMAP.md](ROADMAP.md).

## The Marvel Champions rules (`games/marvel_champions/deckbuilder.py`)

Marvel's rules follow MarvelCDB's own deck validation (`app.deck.js` in its source), so a
deck that's legal there is legal here.

- **The hero is the identity.** Each hero is listed once, by its main code (`01001a`)
  and named with its alter ego ("Spider-Man (Peter Parker)"). Third forms (Ant-Man,
  Wasp and Archangel's `c` cards) aren't separate heroes.
- **The hero's own set** (its `card_set_code`, set type `hero`) is added at printed
  quantities when the deck is started, is always allowed, and is grouped as "Hero
  cards". "Hero special" set-aside cards aren't deck cards.
- **Never allowed:** encounter cards, other heroes' cards, and any other card that
  belongs to a set (campaign cards, Civil War leaders). **Always allowed:** basic cards.
- **Aspect** is a dropdown (`deck.meta["aspect"]`, as on MarvelCDB): Aggression,
  Justice, Leadership, Protection or 'Pool. Until one is picked every aspect is open,
  and validation warns.
- **Hero exceptions are data on the hero card:**

  | Data | Hero | Effect |
  |---|---|---|
  | `deck_requirements {"aspects": 2}` | Spider-Woman | two aspects (`aspect`, `aspect2`), equal counts |
  | `deck_requirements {"aspects": 4, "limit": 1}` | Adam Warlock | all four aspects in equal counts, exactly one copy of each card |
  | `deck_options [{type, trait, resource, limit}]` | Gamora, Cyclops, Cable, Wonder Man | extra cards from any aspect, offered in order with their limits |
  | `deck_options [{name_limit, use_deck_limit}]` | Maria Hill | up to N different S.H.I.E.L.D. supports |

- **Deck size** is 40–50, hero cards included and permanents not.
- **Copy limits** are per card: `deck_limit`, usually 3, or 1 for "Max 1 per deck".
  Reprints are one card, so the core *Energy* and a reprint share the limit. Different
  cards that share a name each have their own limit, like the Peter Parker and Miles
  Morales *Spider-Man* allies. MarvelCDB does the same.
- **Codes from MarvelCDB decks** are mapped: a reprint's code (`35024` → `01088`) and a
  two-sided card's back code (`34002b` → `34002a`) stand for the card. The catalog keeps
  each card's reprint codes as `attrs["reprints"]` for this.
- **Printing:** the deck's **Print** choice can add the hero's obligation and nemesis
  set (`<hero set>_nemesis`), which you need to play. They're in the pool as kind
  `encounter`, never legal in a deck.
- **Import and sync** use MarvelCDB's public API, which matches ArkhamDB's
  (`/api/public/decklist/N`, `/api/public/deck/N`; `hero_code`, `slots`, `meta` with the
  aspect). Sync works the same as for Arkham.

**Checked against real data:** 2,977 decklists published on MarvelCDB over 60 days.
2,947 validate legal, including every deck for the special heroes above. The other 30
break MarvelCDB's own rules too (32- to 92-card decks, off-aspect cards, a "Max 1" card
twice); MarvelCDB lets them be published anyway.

Not yet: MarvelCDB's "current" format (legacy packs excluded) and campaign-mode cards.

## The Star Wars LCG rules (`games/swlcg/deckbuilder.py`)

Decks are built from **objective sets**: an objective and the five command cards
printed with it, always together. So the builder's "cards" are sets: the pool holds one
entry per set (its objective, with the set's cards in `attrs["members"]`), and slots
count sets. Command cards are in the pool too (kind `command`, hidden from the list) only
so printing and image checks find them. **Print** expands each set into its six cards.

From the Core Set rulebook:

- The identity is an **affiliation** card (all three printings of each are offered);
  it fixes the side.
- **At least 10 sets**, all from that side. Any affiliation's sets are allowed unless the
  objective says "[affiliation] affiliation only" (`affiliation_lock`).
- **At most 2 copies** of a set, or 1 if it says "Limit 1 per objective deck"
  (`is_limited`).

Hovering a set shows the objective with its five cards; clicking it opens the set, every
card's image included (`plugin.related_cards`, a hook any game can use for cards that
come together). Objectives and missions are landscape cards, shown upright everywhere
(`display_rotation`); a scan already stored landscape is shown as is (`web._open`).

The sets are searchable by every card in them, and filterable by what they contain and
their Force icons. Balance of the Force's multiplayer objectives (outside numbered sets)
follow that expansion's own rules and aren't offered.

## The City of Heroes rules (`games/city_of_heroes/deckbuilder.py`)

From the Technical Rules (v0.545, rules 103.1 and 506.2):

- The identity is the **hero**. Its two **starting powers** are added when the deck is
  started.
- **At least 40 cards** besides the hero and one copy of each starting power; no maximum;
  **at most 3 copies** of a card. A deck has only one hero.
- **Warnings** (legal, but probably not wanted): another hero's **signature power**, and
  a power no super in the deck has the powerset for (the hero's and any sidekick's in the
  deck; "Common Pool" powers count as usable by anyone, which the rules don't spell out).

"Only cards my hero can take" hides other heroes and their signature powers; "Only powers
my supers can use" applies the powerset check.

## The Middle-earth CCG rules (`games/meccg/deckbuilder.py`)

From the Council of Elrond's Official Game Rules (deck construction, 1.3-1.7). A deck has
no identity card: **Playing as** (Wizard, Ringwraith, Fallen-wizard, Balrog) and **Game
length** are choices, and the deck has four parts (deck sections): the **play deck**
(main), **location deck**, **sideboard** and **pool**.

- **Play deck:** 30-50 resources and as many hazards (cards playable as either count as
  either), up to 10 non-avatar characters, up to 3 avatars (not three different ones), and
  at least 12 creatures, with agents-as-hazards, "Ahunt"/"at Home" Dragons, creatures also
  playable as events and Spawn permanent-events counting half.
- **Location deck:** sites only; any number of havens, one of each other site.
- **Sideboard:** at most 30, 35 or 40 cards by game length.
- **Pool:** up to 10 non-avatar characters and 2 non-unique, non-hoard minor items; for a
  Fallen-wizard, Stage resources worth exactly 3 stage points (at least one non-unique).
- **Across play deck, sideboard and pool:** one copy of a unique non-avatar card, three of
  a non-unique card (Fallen-wizard: two of characters and hero/minion resources), havens
  exempt; agents' total mind at most 36; avatar-specific cards need that avatar.
- **By alignment** (`_allowed`): which avatars, characters (Balrog: minion Orcs and Trolls,
  mind under 9), resources (hero/minion, the other side's items, Stage for Fallen-wizards,
  Balrog's faction races) and sites (including the five shared Balrog sites and the minion
  sites a Balrog needs its own version of) each may use, and the Fallen-wizard and Balrog
  banned lists. Agents count as hazards for Wizards and Balrogs, characters otherwise.

Not checked: the 10 extra sideboard cards against Fallen-wizard opponents, the
Fallen-wizard two-copies split for hazards played as resources, and the starting-company
draft (a game-time choice).

## The Lord of the Rings LCG rules (`games/lotrlcg/deckbuilder.py`)

From the Rules Reference (deck construction) and RingsDB's own deck validation
(`app.deck.js` in its source, github.com/Alsciende/ringsdb), so a deck that's legal there
is legal here.

- **No identity card.** A deck has 1 to 3 **heroes**, kept in the deck's slots as RingsDB
  keeps them and grouped first. The hero picked under **New deck** becomes the first one
  (`start_deck` moves it into the slots); the rest are added like any card. Deck lists show
  the heroes under "Built around" (`built_around`).
- **Heroes:** one copy each, no two with the same name. Baggins and Fellowship heroes (the
  Saga's Bilbo and Frodo) and RingsDB's "(MotK)" heroes (an ally Messenger of the King
  made a hero) don't count toward the three, as on RingsDB.
- **Draw deck:** at least 50 cards. Uncosted contracts, treasures and player objectives
  don't count, as on RingsDB. At most 3 copies by **title**, across different cards that
  share one (the two Gandalf allies), or the card's deck limit: RingsDB's `deck_limit`, else
  1 for "Limit 1 per deck." in its text. Heroes don't count toward their title's copies (the
  Rules Reference counts the deck, not heroes; RingsDB counts both).
- **Spheres aren't a rule:** any card may go in, and you need a matching resource to play
  it. **Only my heroes' spheres** is a filter, off by default.
- **Contracts that change deckbuilding** (`CONTRACTS`): Bond of Friendship (4 heroes of
  different spheres, exactly 50 cards, 10 of each sphere, 2 copies by title), Council of the
  Wise (1 copy by title), Messenger of the King (2 heroes), The Grey Wanderer (1 hero), At
  the End of All Things (2 heroes), Forth, The Three Hunters! (no allies), The Gifts of
  Galadriel (half allies, half attachments) and Into the West (equal numbers of costs 1 to
  5). RingsDB checks none of these.
- **Stats:** heroes, starting threat (Mirlonde and Folco Boffin's reductions counted, as on
  RingsDB), draw deck size, average cost. **Draw odds:** 6-card hand, one card a round;
  heroes and set-aside contracts aren't drawn.
- **Import and sync** use RingsDB. Published decklists come from its public API
  (`/api/public/decklist/N`: `heroes`, `slots`, `sideslots`, `version`). RingsDB has no
  public API for decks, so a shared deck (`/deck/view/N`) is read from its page, which
  passes the same JSON to `app.deck.init(...)`; that works only when the owner shares their
  decks. Cards are found by RingsDB code through `pool.aliases`, built from each card's
  `attrs["ringsdb_codes"]` (one per printing, see UPDATING_GAMES.md). Unknown codes stay
  in the deck and are reported.

**Checked against real data:** 6,179 decklists published on RingsDB (every tenth day,
June 2014 to December 2026). Every card code but 27 (seven campaign treasures, which come
from Hall of Beorn's encounter export, not in that test) found its card, by name. 6,009
validate legal. The other 170 break the rules too, and RingsDB publishes them anyway: 126
have fewer than 50 cards (RingsDB lets 30 to 49 through as "not for tournament play"), 15
break Bond of Friendship, 19 have too many heroes, 10 go over a copy limit outside Bond
decks (two Magic Rings), and one combines five contracts. Starting threat matches
RingsDB's stored value for all but 12, older decklists saved before RingsDB counted Folco
Boffin or that count a "(MotK)" hero for Mirlonde and Folco, which RingsDB's own builder
doesn't.

Not yet: card art crops (`[art]`) and campaign-mode cards (boons, burdens).

## Card effects engine (`deckbuilder/effects/`)

The Arkham simulator reads its card effects through a game-agnostic core, so another
game's simulator (Marvel Champions is the likely next) can reuse the parsing, checking
and running and only supply its own words and its own game loop. The entry format is
described for Arkham in [SIMULATOR.md](SIMULATOR.md#format); this is the developer view.

| File | Role |
|---|---|
| `effects/expr.py` | `compile_expr(text, functions, names, attrs)`: BuildQL's tokenizer, a small parser, and closures (no `eval`). `Context(lookup, **vars)` is what a closure reads names from. `WILD` is a value that matches any comparison, for asking "could this ever apply?" |
| `effects/core.py` | `Vocabulary`, `Compiler`, `compile_entry` / `compile_table` → `Entry` (facts, `abilities`, `on(when)`), `Ability` (`when`, `cond`, `cost`, `do`, `limit`, `target`, game fields), `Effect`; `run(do, ctx, game)`, `use(ability, ctx, game)`, `summary(do)`; `Lasting` / `LastingEffects` |
| `effects/loader.py` | `load_table(vocab, bundled, override, upgrade)`: reads the bundled table and the server's `data/custom/<game>/` file, lays one over the other (`null` removes), runs an optional `upgrade` shim on old entries, compiles, and returns entries plus problems |

**A game supplies a `Vocabulary`**: its triggers (each with the extra names its
context adds, e.g. Arkham's `after_test` adds `test`), state names and functions for
expressions, and checkers for its cost kinds, effects, facts and extra ability fields.
A checker gets `(value, compiler)` and returns a list of problems, or `(problems,
compiled)` to keep a compiled form (`compiler.expr(...)`, `compiler.amount(...)` and
`compiler.effects(...)` compile nested parts). `attrs` lists each name's attributes so
`test.margn` is caught at load with a "did you mean" hint. `@vocab.handler("name")`
registers a Python function an entry can name with `"handler"`.

**The game then**:

- fires its triggers: `entry.on("after_test")` gives that entry's abilities for the
  moment, `ability.ok(ctx)` checks the condition;
- decides which abilities to use and pays their costs (the core has no policy and no
  notion of resources);
- calls `use(ability, ctx, game)` or `run(do, ctx, game)`, which, for each effect in
  order, skips it if its `if` fails, resolves `target` through
  `game.choose_target(spec, ctx)`, evaluates the amount, holds `lasting` effects in
  `game.lasting`, and otherwise calls `game.apply(effect, amount, ctx)`. A result named
  with `"as"` is bound in the context for the effects after it;
- calls `game.lasting.expire(event)` when an event in a lasting effect's `until` happens.

`summary(do)` adds up an effect list's plain numbers (`{"draw": 1, "heal_either": 1}`)
for a policy that wants to value an ability without running it; conditional and
computed effects are left out. `Ability.plain` says whether an ability is plain enough
for that.

Arkham's pieces: `games/ahlcg/sim_vocab.py` (the vocabulary), `simulate.py` (`Run.apply`,
`Run.ctx` and the trigger sites), `sim_convert.py` (old format → new, used by the loader
as its `upgrade`), `sim_handlers.py`.

## Tests

`tests/test_swlcg_deckbuilder.py`, `tests/test_city_of_heroes_deckbuilder.py` and
`tests/test_meccg_deckbuilder.py` cover those games' rules the same way; the MECCG tests
also cover deck sections end to end through the web routes.

`tests/test_marvel_deckbuilder.py` does the same for Marvel Champions (hero sets,
aspects, Spider-Woman, Adam Warlock, Gamora's limit, MarvelCDB code mapping, printing
the obligation and nemesis, and the web page).

`tests/test_ahlcg_simulate.py` covers the Arkham deck simulator: chaos bag parsing and
pass chances, the effects table, its checks, old-format conversion and server overrides,
repeatable runs, the commit policy, and the Simulate page; `tests/test_ahlcg_lasting.py`
covers lasting effects and "this turn / this round" conditions;
`tests/test_ahlcg_chaos_bag.py` covers bless and curse tokens, sealing and token fixes. `tests/test_sim_golden.py`
runs 38 real decks and compares the reports' fingerprints with stored ones, so engine
refactors can't change results unnoticed. `tests/test_effects_core.py` covers the
effects core with a small Marvel Champions vocabulary as the second game.

`tests/test_deckbuilder.py` uses small synthetic Arkham cards, so it runs offline. It
covers:

- pool building and aliases
- legality: class/level, signatures, faction choice, `not`, limits
- deck size with permanents and Underworld Support
- copy limits by title, XP
- title disambiguation
- filter defaults vs. submitted values
- markup escaping
- deck storage, and migration of an old `index.db`
- a full create/edit/export/delete run through the web routes

Run everything with `.venv/bin/python -m pytest`.

## Game icons (`tcgnecro/icons.py`)

SVG icons live in `static/icons/<game>/<name>.svg` (Arkham's come from the
[ArkhamDivider](https://github.com/neizerth/ArkhamDivider) icon set; credits and license status in README.md). `icons.icon(game, name, title, css)` draws one as a CSS
mask (`.gi`), so it takes the surrounding text color, or a class color such as
`.gi.faction.guardian`; a missing file draws nothing. Card text tokens use the icon
named after the token, or `svg` in `[icons]` (`fast` uses `free`), falling back to the
text label. Plugins add row icons with `row_icons(card)` and use `self.icon()` in
`detail_fields`. Arkham's mapping of cycles, packs and encounter sets to icons is in
`games/ahlcg/icons.py`: the encounter code, then the set's name, then `ENCOUNTER_ICONS`
overrides and a close-spelling match; `CYCLE_ICONS`, `PACK_ICONS` and `PACK_NAME_ICONS` for
campaigns, starter decks and standalone scenarios. An icon name ending in `~inv` is drawn
reversed (light on a dark disc): "Return to" boxes use their original campaign's icon that way.
The card viewer calls a game module's `encounter_icon(code, name)` and
`pack_icon(pack, cycle)` when it has them. `tcgnecro icons` lists what is unmatched.
