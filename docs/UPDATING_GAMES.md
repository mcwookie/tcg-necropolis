# Updating a game

A game has three independent layers. A new expansion can touch all three:

| Layer | Where | Updated by |
|---|---|---|
| **Card data** (names, packs, rules text) | ArkhamDB for `ahlcg`; JSON in the repo for `swlcg` | `tcgnecro catalog <game>` |
| **Card images** | `data/collections/<game>/<collection>/` | dropping in files, then `tcgnecro reindex` |
| **Deck builder rules and config** | `tcgnecro/games/<game>/deckbuilder.py` / `.toml` | editing code (only when the expansion adds something new) |

Nothing needs a server restart: the running app notices a reloaded catalog or a reindex
on the next request.

---

## Arkham Horror: adding a new expansion

### 1. Card data

ArkhamDB usually lists new packs around release. Check that it's there:

```bash
curl -s https://arkhamdb.com/api/public/packs/ | python3 -m json.tool | grep -A2 '"name"' | tail -20
```

Then re-download and reload:

```bash
.venv/bin/tcgnecro catalog ahlcg --refresh
```

That replaces `data/cache/ahlcg/` and the `ahlcg` rows in `index.db`. Without
`--refresh`, `catalog` reuses the cached download. Use that form to reload after a code
change without hitting ArkhamDB.

**Collection page groups:** packs are grouped by ArkhamDB's cycle number. A new campaign
cycle is named after its first pack automatically. Non-campaign cycle numbers (starter
decks, standalone scenarios...) get their labels from `CYCLE_LABELS` in
`games/ahlcg/__init__.py`. If a new kind of product shows up with a number missing there,
add a label. New packs start unticked in everyone's collection.

**Repackaged expansions** (the "Investigator Expansion" / "Campaign Expansion" boxes)
need nothing extra. ArkhamDB marks them with `reprint_type`, and `load_catalog` gives
their reprinted cards versions under the new pack code automatically.

### 2. Card images

Images are named `{card code}@{pack code}.{jpg|png}`, with extra sides as `~back`,
`~back2`, … and bled scans as `.bleed` before the extension:

```
11001@tskc.jpg           front
11001@tskc~back.jpg      back (investigators, double-sided cards)
11001@tskc.bleed.jpg     the same front with bleed
```

Card and pack codes are ArkhamDB's: open the card on arkhamdb.com and the URL ends in
the card code. The pack code is in the pack's URL (`/set/tskc`).

Either add the files to an existing collection folder, or start a new one, which keeps
a set's scans together and makes them easy to share:

```bash
mkdir -p data/collections/ahlcg/ahlcg-tskc
cat > data/collections/ahlcg/ahlcg-tskc/manifest.toml <<'EOF'
game = "ahlcg"
version = "1.0.0"
language = "en"
EOF
cp ~/scans/tskc/*.jpg data/collections/ahlcg/ahlcg-tskc/
.venv/bin/tcgnecro reindex
```

`reindex` prints a line for any image whose sides don't add up (a back with no front,
`back2` without `back`). Check the result:

```bash
.venv/bin/tcgnecro list                         # image counts per collection
```

In the web app, the Proxies page's pack picker greys out cards without an image (and marks
packs with none as "(no images)"), and in the deck builder, cards without images show no
thumbnail on hover.

Images whose code doesn't match any card still index, but they can't be printed by
name. The usual cause is a typo in the code, or a card ArkhamDB marks hidden.

To share a collection, zip the folder with the images under `images/`:

```bash
cd data/collections/ahlcg/ahlcg-tskc && mkdir -p /tmp/pack/images && cp *.jpg /tmp/pack/images/ \
  && cp manifest.toml /tmp/pack/ && (cd /tmp/pack && zip -r ~/ahlcg-tskc.zip .)
```

`tcgnecro import ahlcg-tskc.zip` (or upstream Proxy Nexus, renamed to `.pnx`) reads it. A
plain zip of the folder works too, and so does a zip of loose images without a manifest:
`tcgnecro import scans.zip --game ahlcg`.

### 3. Deck builder: does the expansion add anything new?

Most expansions need **no code changes**: new investigators bring their own
`deck_options`, and new player cards are just data. Check these four things:

**a) New kinds of deckbuilding rules.** List any option keys the engine doesn't know:

```bash
.venv/bin/python - <<'EOF'
import json
known = {"faction", "faction_select", "option_select", "deck_size_select", "level", "type",
         "trait", "slot", "uses", "text", "tag", "permanent", "not", "limit", "atleast",
         "ignore_match", "error", "name", "id", "base_level", "size"}
for c in json.load(open("data/cache/ahlcg/cards.json")):
    for o in c.get("deck_options") or []:
        extra = set(o) - known
        if extra:
            print(c["code"], c["name"], sorted(extra))
EOF
```

Unknown keys are currently ignored, which makes the option more permissive than it
should be. To support one, add a check in `AhlcgPlugin.option_matches` (and to `known`
above), plus a test in `tests/test_deckbuilder.py`.

**b) New player cards that change deckbuilding in their text** (like "Your deck size is
increased by 5"). Search the new pack's cards for "deck size" or "deckbuilding". Add size
changes to `DECKBUILDING_CARDS` in `games/ahlcg/deckbuilder.py`. Other effects go in
`_special_problems` (checks) or `_options` (extra allowed cards). Key them by English
card name so reprints are covered.

**c) New text icons.** Card text uses `[token]` for icons. List the tokens the config
doesn't draw:

```bash
.venv/bin/python - <<'EOF'
import json, re, tomllib
icons = tomllib.load(open("tcgnecro/games/ahlcg/deckbuilder.toml", "rb"))["icons"]
seen = {t for c in json.load(open("data/cache/ahlcg/cards.json"))
        for t in re.findall(r"\[([a-z_]+)\]", (c.get("text") or "") + (c.get("back_text") or ""))}
print(sorted(seen - set(icons)))
EOF
```

Add any that matter to `[icons]` in `deckbuilder.toml`. Undrawn tokens just show as
`[token]`.

**d) New landscape card types.** If an expansion introduces a landscape card type, add it
to `LANDSCAPE_TYPES` in `games/ahlcg/__init__.py` so it displays upright.

**e) New filter values.** A new slot, card type or class needs adding to the matching
`[[filters]]` `options` list (and `[colors]` for a class) in `deckbuilder.toml`.
Otherwise the cards still appear, but can't be selected by that filter.

**f) Deck simulator effects.** New cards count for their icons, cost and slots straight
away. For the expansion's most-played cards with simple effects (skill bonuses,
weapons, card draw, resources), add entries to `games/ahlcg/sim_effects.json` in the
format described in [SIMULATOR.md](SIMULATOR.md). A new campaign's chaos bags go in
`games/ahlcg/chaos_bags.toml`. `tests/test_ahlcg_simulate.py` checks the effects table.

Finally:

```bash
.venv/bin/python -m pytest
```

### Errata and taboo updates

Errata and new taboo lists arrive with the next `catalog ahlcg --refresh`, which saves
ArkhamDB's taboo lists to `data/cache/ahlcg/taboos.json` along with the cards. A plain
`catalog ahlcg` downloads them only if that file is missing (so an existing server gets
them on its next catalog run without re-downloading every card). The deck builder never
fetches them itself; if the download fails the catalog still loads, with a warning, and
decks that name a taboo list get a warning that it isn't applied.

---

## Star Wars LCG: adding or correcting a pack

SWLCG's data is bundled in the repo because there is no maintained online source:

- `tcgnecro/games/swlcg/swlcg_packs.json`: `{"code", "name", "position"}`. `position` orders
  packs; newer is higher. The Collection page groups packs by position (`DELUXE_POSITIONS`
  and `CYCLES` in `games/swlcg/__init__.py`); a new pack needs an entry there or it goes
  under "Other packs".
- `tcgnecro/games/swlcg/swlcg_cards.json`: one entry per card. See the docstring in
  `games/swlcg/__init__.py` (and upstream's `models.rs`) for the fields. `unique_id` is
  the card id used in image names, and `label` is the title used in decklists, so make it
  unique (add `(set.number)` when a name repeats).

After editing:

```bash
.venv/bin/tcgnecro catalog swlcg
# images: {unique_id}@{pack code}.png in data/collections/swlcg/<collection>/
.venv/bin/tcgnecro reindex
```

Commit the JSON changes; they are the source of truth for this game.

The deck builder reads extra fields on each card (`is_limited`, `affiliation_lock`, cost,
Force icons, resources, traits, text...; listed in `games/swlcg/__init__.py`). They came
from the public-domain [swlcg-json](https://github.com/jgornick/swlcg-json) data set. A new
card needs at least `objective_set_number`/`objective_set_sequence` (so it joins its set)
and, on objectives, `is_limited` and `affiliation_lock`.

**Middle-earth CCG and City of Heroes** work the same way: bundled JSON, then
`tcgnecro catalog meccg` / `tcgnecro catalog city_of_heroes`. Their deck builders also read
extra fields, documented in each game's `__init__.py`: for MECCG from the Council of
Elrond's card database (uniqueness, avatars, agents, mind, subtypes, havens, stage
points...), for City of Heroes from the Homecoming wiki's card pages (powersets, starting
powers, signature powers' heroes...).

---

## Marvel Champions: Collection page waves

The Collection page groups Marvel packs by wave: the Core Set or a campaign box, then every
hero and scenario pack after it in MarvelCDB's pack order. MarvelCDB's API doesn't say which
packs are campaign boxes, so their codes are listed in `WAVE_STARTS` in
`games/marvel_champions/__init__.py`. When a new campaign box comes out, add its code there
and run `tcgnecro catalog marvel_champions --refresh`; until then its packs join the previous wave.

## Marvel Champions: two-sided cards named differently

A two-sided Marvel card is its front code (`27088a`), with the other face as `~back`. Some
collections file faces under the plain code (`27088@sm.jpg`) or the hidden second-face code
(`27088b@sm.jpg`); those images match no card. To rename them:

```bash
python -m tcgnecro.games.marvel_champions.faces plan     # writes faces-plan.tsv + faces-review.html
# open faces-review.html; in faces-plan.tsv change ACTION to front/skip where needed
python -m tcgnecro.games.marvel_champions.faces apply faces-plan.tsv
tcgnecro reindex                                         # or restart the Docker container
```

Renames whose right name is certain are planned as-is. A second face whose card has no
front image is marked REVIEW, because a few of those files are really the front.

## The Lord of the Rings LCG: card data and images

Card data comes from three places, downloaded together into `data/cache/lotrlcg/` by
`tcgnecro catalog lotrlcg --refresh` (without `--refresh`, the cached copy is reused):

- **Hall of Beorn** (`hallofbeorn.com/Export/PlayerCards`, `EncounterCards`, `QuestCards`,
  `ALeP`): every official card, including encounter, quest and Nightmare cards, and most
  community (ALeP) cards.
- **RingsDB** (`ringsdb.com/api/public/cards/`, `/packs/`): pack release dates, and player
  cards Hall of Beorn lacks (e.g. the Messenger of the King hero versions).
- **DragnCards** (the LOTR plugin's `alep` branch, `tsvs/`): ALeP encounter and quest cards
  Hall of Beorn's ALeP export lacks. If GitHub refuses (rate limit), the previous copy is kept.

Images use Hall of Beorn's printing slug as the card id, as upstream Proxy Nexus does:
`aragorn_revcore@revised_core_set.jpg` is Hall of Beorn's `Aragorn-RevCore`, in the
Revised Core Set. Open a card on hallofbeorn.com: the URL ends in its slug. Lower-case it
and turn every character that isn't a letter or digit into `_`. The pack id is the pack's
name done the same way (`the_hobbit__on_the_doorstep`). ALeP cards and RingsDB-only cards
have no slug and use `{name}_{pack}` instead (`makeshift_raft_the_brandywine_pursuit`).

Printings of the same card (same title, type, sphere, stats and text on both faces) are
one card, whose id is its earliest printing's slug. Titles shared by several cards get the
slug's ending (`Aragorn (Core)`, `Aragorn (TLR)`), or for cards with no slug the pack name
(`Aragorn (ALeP - Blood in the Isen)`).

**RingsDB codes:** RingsDB decks name cards by RingsDB code, one per printing. Each card
keeps every printing's code in `attrs["ringsdb_codes"]` for deck import. Hall of Beorn's
`RingsDbCardId` is used when RingsDB has that code under the same name (a few printings,
like the Dream-chaser hero pack's, carry another card's code and are dropped); otherwise
the code is found in RingsDB's data by pack, position and name. That covers ALeP cards
too, which RingsDB hosts. Messenger of the King heroes share their original's position in
RingsDB's pack, so positions only skip RingsDB cards that Hall of Beorn or DragnCards
already have. When RingsDB has two cards with one name in one pack, the same card listed
twice keeps one id and both codes; a different card (the two "(MotK) Anborn" heroes, or
ALeP's and FFG's Messenger of the King packs, which share a pack id) gets its pack
position added to its id (`_motk__anborn_messenger_of_the_king_allies_114`).

**Release dates:** RingsDB dates some reprint products by their original contents. FFG's
own release dates in `games/lotrlcg/ffg_release_dates.json` win; add a line there for a
new official product.

**Collection page groups:** packs are grouped by RingsDB's cycle number (`cycle_position`
in its packs API), named by `CYCLE_LABELS` in `games/lotrlcg/__init__.py`. A number
missing there is named after its first pack, so a new cycle works without changes; add a
label to put a deluxe box in the same group as its cycle. Hall of Beorn packs RingsDB
doesn't list find their cycle by name: "X Hero Expansion", "X Campaign Expansion" and
"X Preorder Promotion" join X's group, and `CYCLE_ALIASES` covers the rest (the revised
saga boxes). An official pack left over goes under "Other packs".

## Fixing or replacing a single image

Overwrite the file in the collection folder, keeping its name. If the name changed, run
`tcgnecro reindex`. Thumbnails regenerate automatically, since they are keyed by the file's
modification time.

## Checklist

- [ ] `tcgnecro catalog <game> --refresh` (Arkham) or edit JSON + `tcgnecro catalog <game>` (SWLCG)
- [ ] Images named `{code}@{pack}.ext`, in a collection folder; `tcgnecro reindex`; no warnings
- [ ] Arkham: no unknown `deck_options` keys; deckbuilding cards added to `DECKBUILDING_CARDS`
- [ ] New `[icons]`, filter options and colors in `deckbuilder.toml` if needed
- [ ] Arkham: simulator effects for popular new cards; the new campaign's chaos bags
- [ ] `pytest` passes; spot-check a new investigator's deck in the builder
