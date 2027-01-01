# Using TCG Necropolis

## Starting the app

```bash
cd /path/to/tcgnecro
.venv/bin/tcgnecro serve                 # http://127.0.0.1:8000, this machine only
.venv/bin/tcgnecro serve --host 0.0.0.0  # reachable from your network
.venv/bin/tcgnecro serve --reload        # restart on code changes (development)
```

Printing proxies is off until an admin turns it on for your profile; until then nothing
in the app mentions it. See [Proxy printing](ACCOUNTS.md#proxy-printing).

Your profile name (top right)
opens your profile page; **Sign out** is next to it.

Dates and times are shown in your device's time zone. To use a fixed zone instead (for
example on a computer whose clock is set to UTC), pick one under **Time zone** on your
Profile page.

Light or dark colors follow your device's setting. To always use one, pick **Light** or
**Dark** under **Theme** on your Profile page; it applies on every page and every device
you sign in from.

### Signing in

The first time anyone opens the app, it asks for a name and creates the **admin**
profile. After that, the sign-in page lists everyone's profiles: click yours. Admins add
profiles for friends on the Profile page. Details, and why this is LAN-only for now:
[ACCOUNTS.md](ACCOUNTS.md).

First-time setup, if `data/` is empty:

```bash
.venv/bin/tcgnecro catalog                     # card data for every supported game
.venv/bin/tcgnecro import /path/to/swlcg.pnx   # one or more image collections
.venv/bin/tcgnecro import /path/to/ahlcg.pnx
```

## Getting around

After signing in you land on the **games page**: a grid of every loaded game's logo,
with how many decks you have and how many packs you own in each. Click a logo to open
that **game's page**, which shows:

- the game's logo and description, and how many expansions, cards and card scans the
  app has for it, plus how many packs you own;
- buttons to **Print proxies** (if it's on for you), start a **New deck**, open the **Card viewer**, and
  **Manage collection**, each opened on this game;
- your five most recently changed decks for the game, with a link to all of them (and
  to decks others have shared with you);
- a summary of your collection for the game.

Click **TCG Necropolis** at the top left on any page to go back to the games page. Pages
about one game also show its name next to it, linking back to that game's page.

### Logos

Put a game's logo in `tcgnecro/static/logos/<game id>.svg` (or `.png`, `.webp`, `.jpg`),
for example `static/logos/ahlcg.png`. A game without one gets a text tile in its
colors, set by `LOGO_TILE` in `tcgnecro/games/<id>/__init__.py`; its description is
`DESCRIPTION` in the same file. A wide image around 2:1 fits the tiles best.
If a game has more than one, the first of svg, png, webp, jpg wins.

The logo is scaled to fit its box (110 px tall on the home page, 150 px on the game
page), never cropped. For crisp results on high-DPI screens, trim it to the logo
with a few pixels of margin and size it to fit 520×300. Use a transparent
background (so not `.jpg`): the tile behind it is white in light mode and dark grey
in dark mode, so the logo must read on both. White lettering needs a thin dark
outline to show up in light mode. The bundled logos are webp, about 10–50 KB each.

## Proxies page

Open it with **Print proxies** on a game's page (`/proxies?game=<id>`). This page, and
every other way to print below, needs [proxy printing](ACCOUNTS.md#proxy-printing) turned
on for your profile.

1. The game you came from is selected; you can switch games in the top bar.
2. Build the **proxy list** on the right. Three ways to add cards, which all land in the
   same list:
   - **Pick cards from a pack.** Choose a pack to see its cards in pack order, tick the
     ones you want (or **Select all**), then **Add … to list**. Each card starts at its
     count in the pack where the game's data has one (Arkham and Marvel), else 1. Greyed
     cards have no image in any collection; "art from …" means the pack's own printing
     has no image, so another printing's art stands in.
     **Owned packs / All packs** switches the pack dropdown between the packs you've
     marked on the Collection page and every pack. It starts on Owned packs for games
     where you've set up a collection.
   - **Add a card by name.** Autocompletes; Enter adds one copy.
   - **Paste a decklist** (see the syntax below) and **Add to list**.

   Each row prints that exact printing, so a card picked from a later pack prints that
   pack's art. Use **−** and **+** (or type a number) to set how many copies; **−** at 1,
   or **×**, removes the row. Adding a card that's already listed raises its count.
   The list is kept in this browser per profile and game, so a reload or switching games
   doesn't lose it; **Clear list** empties it.
3. **Preview** shows what will print and which names weren't found. Click a card to see
   it full size: **Front**/**Back** switch sides, ←/→ (or the arrows) step through the
   preview, and Esc or a click outside closes it. **Open original** opens the scan itself
   in a new tab.

   Landscape cards (Arkham investigators, acts and agendas) are stored sideways in
   collections so they print in a portrait slot. Everywhere on screen (here and in the
   deck builder) they're shown turned upright. PDFs keep them as stored.
4. Choose layout options and **Download PDF**.

PDF options:

| Option | Meaning |
|---|---|
| Page | letter or A4 |
| Layout | `edge`: cards touch. `gap`: 1/8" between cards. `margin`: each card shrunk 1 mm per side |
| Cut lines | `margins`: ticks outside the grid. `full`: lines across the page. `none` |
| Double-sided | Backs go on alternating pages, mirrored for duplex printing. Cards with no back image of their own get the game's generic back |
| Compact images | Re-encodes cards as 300 DPI JPEGs. Much smaller files; turn off for maximum quality |

### Decklist syntax

```
3x Machete
2 Deduction                     # "3x" and "3" both work; comments start with #
Shrivelling (5)                 # upgraded Arkham cards include their level
Machete [core]                  # pick a printing (pack code or variant name)
Machete [core:16:ahlcg]         # [printing:position:collection]
```

Names match ignoring case and punctuation. When several cards share a name, the
catalog title includes something to tell them apart, e.g. `Darth Vader (234.2)` in SWLCG
or `Daisy Walker (rod 1)` in Arkham. Use the autocomplete to find the exact title.

## Collection page

**Manage collection** on a game's page records which packs you own, separately for each
game (tabs at the top switch games). Packs are grouped by cycle; tick a cycle's name to select all of it. Save when
done. Arkham groups by ArkhamDB's cycles; Star Wars LCG puts the Core Set and deluxe
boxes together, then each Force Pack cycle; Marvel Champions groups by wave (the Core Set
or a campaign box and the hero and scenario packs released after it); LOTR LCG groups by
RingsDB's cycles (a deluxe box with its cycle), then Nightmare decks, then ALeP's cycles.

- Owning a repackaged box, like *The Dunwich Legacy Investigator Expansion*, counts as
  owning the player cards from the original Dunwich packs. Owning the Revised Core
  counts for its reprints of Core cards.
- Until you save a collection for a game, nothing in the deck builder filters by
  ownership. **Clear** returns a game to that "not set up" state. Owning nothing is
  different: that is a saved, empty collection.
- New packs added to the catalog (e.g. after `tcgnecro catalog ahlcg --refresh`) start
  unticked.

## Card viewer

**Card viewer** on a game's page lists every card in the game, the same way the deck
builder's card list does, but without a deck. Click a card for its details; hover for
its image. A double-sided card (a location, an act, an investigator) shows both faces
on hover and in its details, when your collection has a scan of the back.

- Under each card's name: its set and number in it (`Core Set #16`) and, for cards in an
  encounter set (Arkham) or card set (Marvel Champions), its place in that set
  (`The Gathering 3/16`). The card's details show the same, for the copy you clicked.
  A pack named like its encounter set (Arkham's mythos packs) gets its campaign in front:
  `The Forgotten Age: The Boundary Beyond #187 The Boundary Beyond 27/36`.
- Every copy is listed: a set with three copies of Ghoul Minion shows three lines,
  numbered on through the encounter set. **One line per card** hides the extra copies.
- **Show as** switches between the list and thumbnails of the card images. The list
  runs down as many columns as fit, so cards read top to bottom (#2 under #1), and a
  group (an encounter set, a set) is never split between columns: a column runs
  longer instead.
- Click a group's heading to fold it away; **Fold all** and **Unfold all** do every
  group at once.
- Arkham shows the game's own icons: encounter set and campaign icons on headings and
  set details, class, slot and skill icons on player cards, and symbols such as
  action, fast and per investigator in card text (the deck builder uses them too).
  `tcgnecro icons` lists the packs and encounter sets that have no icon yet.

- It shows the whole catalog, not just cards that can go in a deck: encounter and
  scenario cards (locations, enemies, acts, villains...) are listed too, grouped by
  their type after the deck cards. **Show** narrows the list to cards for decks or to
  the other cards. The checkbox filters (class, type...) describe deck cards, so ticking
  one hides the other cards.

- The filters are the deck builder's, minus the ones that need a deck (such as "Only
  cards my investigator can take"). The Query box works too.
- **Sets** picks any number of expansions. Packs are grouped by cycle; tick a cycle's
  box to pick all of it, or open it to pick single packs. A repackaged box shows the
  cards it reprints, as on the Collection page.
- The sort starts on **Set, then number**: release order, then the card's number in its
  set.
- **Group by: Set** lists the cards under one heading per set, in release order. A card
  in more than one chosen set is listed under the first. **Group by: Encounter set**
  gives one heading per encounter set (in the order they're printed), with its cards in
  encounter set order; cards in no encounter set come last.
- **Only cards I own** starts switched off here, even once your collection is set up.
- **Print these cards** (above the list, when the game has scans and you can print proxies) adds every card the
  filters show, not just the first page, to the Proxies page's list and opens it. Each
  card comes from its first chosen set (or its first set, if none are chosen), with as
  many copies as that set has. Cards with no scan are named instead. The cards are
  added to whatever is already in the list.
- The filters are kept in the address, so a filtered view can be bookmarked or shared.

## Decks page

Open it from a game's page: **+ New deck** or **Show all decks** list that game's decks
(`/decks?game=<id>`), and **Show decks for every game** lists them all.

### Starting a deck

Your decks are listed first, followed by **Shared with you**: decks others have shared.

Each of your decks has two buttons at the end of its row:

- **Copy** makes a private copy named "… (copy)" and opens it.
- **Archive** hides the deck from your deck lists (after asking first). Nothing is
  deleted. When you have archived decks, **Show archived decks (N)** under the list
  shows them, marked "archived", with an **Unarchive** button; **Hide archived decks**
  goes back. Archived decks also drop out of the game page's recent decks and counts
  and the simulator's **Compare with** list, and people you shared one with stop
  seeing it. The deck's own page still opens, and says it's archived.

- **New deck:** pick the game, then what the deck is built around (filterable by name or
  trait, or "Only … in my collection"; hover a name to see the card), and optionally a
  name:

  | Game | Built around | Added for you |
  |---|---|---|
  | Arkham Horror | investigator | required signature cards |
  | Marvel Champions | hero | the hero's own cards |
  | Star Wars LCG | affiliation | nothing |
  | City of Heroes | hero | its two starting powers |
  | Middle-earth CCG | nothing to pick | choose **Playing as** and **Game length** in the deck |
  | Lord of the Rings LCG | a first hero | nothing; add up to two more heroes like any card |
- **Import:** paste an ArkhamDB or arkham.build URL (Arkham), a MarvelCDB URL (Marvel Champions) or a
  RingsDB URL (Lord of the Rings). Published decklists (`/decklist/view/…`) and shared
  decks (`/deck/view/…`) both work. Private decks can't be read. A RingsDB deck can be read
  only when its owner has turned on "Share my decks" in their RingsDB account. An
  arkham.build deck (`/deck/view/…` or `/share/…`) can be read when it's saved to an
  arkham.build account or shared; one kept only in your browser can't. If the link opens in
  a private browser window, it will import. Fan-made cards in it are
  recognized when you've added the same content with `tcgnecro import-fmc`.

### The deck page

Opening a deck shows it read-only: the investigator (or hero) card shown large, with
both faces on hover and its details on click, the deck list grouped by type, its checks (size,
XP, legality), and a **Statistics** section beside it (below it on a phone). The
charts depend on the game. For Arkham they are card types, classes, the cost curve
with the average cost, levels, skill icons, slots and the most common traits; each
bar has its count beside it. Charts count copies in the main deck, so two copies of
a card count twice.

Under the charts, **Draw odds** gives the chance of having at least one card of each
type, cost, skill icon, slot and trait (for Arkham; other games use their own
charts) in your opening hand, and by a later turn. Use the − and + buttons, or type a
number, to pick the turn; that column updates as you go. Arkham odds follow the
rules for setup: weaknesses drawn in the opening hand are set aside and replaced,
then shuffled back, and permanents start in play so they're never drawn. After the
opening hand they count one card per upkeep, so turn 3 means 7 cards seen. They
don't count mulligans or extra draws from card effects. Marvel Champions uses your
hero's hand size, and MECCG a hand of 8; in those two games the stepper counts cards
drawn after the opening hand, since how many you draw each round depends on play.
Each table can be folded away by clicking its heading.

From the deck page you can print proxies (if it's on for you), simulate (Arkham), export a text list or
JSON, copy, archive or delete the deck, write notes and manage syncing. To change the
cards, name, visibility or choices such as a secondary class, press **Edit deck**; it
opens the builder below, and **Done** comes back. A new deck opens straight in the
builder. Someone else's shared deck has no Edit button: copy it to make your own.

Card rows show a small crop of each card's art beside its name, in the deck and in
the builder's card list, when the card has a scan. Click it for the card's details.
A server admin tunes where the art is cropped from per card type; see
[DECKBUILDER.md](DECKBUILDER.md) ("Card art").

### The builder

Three columns: **your deck | cards | filters**. The card list is grouped by type, like the deck (Assets, Events, Skills... with a count each), and sorted by name within each group (the **Sort** filter offers other orders); on wide screens each group flows down several columns. On tablets the filters sit above the cards, beside the deck, and on phones everything stacks (the filters fold under a **Filters** bar, search stays in view, and **Deck ↓** jumps to your deck).

- **Filters** come from the game's config. For Arkham, "Only cards my investigator can
  take" is on by default and applies the investigator's deckbuilding rules. **Only cards
  I own** starts switched on once you've saved a collection for the game. With it off,
  cards outside your collection carry a "not owned" tag. Weaknesses
  and campaign cards are hidden by default; tick *Weakness* or *Story / campaign* under
  Type to add a story weakness or a story asset your campaign gave you. Neither counts
  toward deck size.
- **Taboo list** (Arkham): pick one of FFG's taboo lists under the investigator, or
  None. The deck then follows it: chained cards cost extra XP ("+1 XP" on the row),
  unchained ones less, forbidden cards drop out of "Only cards my investigator can take"
  and can't be added, and changed text or deckbuilding applies. A card's details list
  its taboo change. Decks imported from ArkhamDB keep the list they were built with.
  The lists download with `tcgnecro catalog ahlcg` (see
  [UPDATING_GAMES.md](UPDATING_GAMES.md)); until then the picker isn't shown.
- **Query** (under the filters) narrows the list with an expression such as
  `trait = "spell" & level >= 2` or `health + sanity >= 5`. It works in every game;
  **How to write queries** below the box lists the syntax and the game's fields. See
  [BUILDQL.md](BUILDQL.md).
- **Cards:** `+`/`−` change copies (capped at the card's deck limit). Hover a name for
  its image; click it for full text and stats. The list shows every matching card at once, grouped by type.
- **Your investigator or hero** sits at the top of the deck panel. Hover it to see the
  front and back side by side (or stacked, for landscape cards like investigators);
  click it for both sides at full size with the card's text. This needs a `~back` image
  of the card in your collections, which Arkham investigators and Marvel heroes have.
  Any other card with its own back also shows it in its detail view.
- **Your deck:** live counts (cards toward deck size, XP, weaknesses), problems in red
  (errors) or orange (warnings), and cards grouped by type. Problem cards are highlighted.
  - Investigator choices (secondary class, deck size, trait choice) are dropdowns under
    the investigator. Changing one re-checks the card list.
  - **Draw random basic weakness** adds one at random, as the rules require.
  - **Star Wars LCG:** the list shows **objective sets**, not single cards: `+` adds a
    whole set (objective and five command cards). Hover a set to see all six cards;
    click it for the set at full size, each card opening larger in a new tab. A deck needs
    10 or more sets from its side, at most 2 of each (1 for "Limit 1 per objective
    deck"); "[affiliation] affiliation only" sets need that affiliation. Printing prints
    every card of every set.
  - **City of Heroes:** at least 40 cards besides the hero and its starting powers, up to
    3 of each. "Only powers my supers can use" shows powers from the hero's and your
    sidekicks' powersets. Another hero's signature power gets a warning.
  - **Middle-earth CCG:** a deck has four parts. Pick one under **Add to** (top of the
    filters): **Play deck**, **Location deck** (sites), **Sideboard** or **Pool**
    (starting characters and minor items). The list's + and − change that part; the
    deck panel lists each part with its own controls. The checks follow the Council of
    Elrond's rules for the alignment you're **Playing as**. Printing prints all four
    parts.
  - **Marvel Champions:** choose the deck's **Aspect** under the hero (Spider-Woman
    gets two; Adam Warlock takes all four, so there's nothing to pick). "Only cards my
    hero can take" then shows the aspect's cards, basics, and any extra cards the hero
    allows. The hero's own cards are fixed at their printed quantities. **Print** chooses
    whether proxies include the hero's obligation and nemesis set.
  - **Print proxies** opens the PDF options and prints the whole deck, including the
    investigator, signatures and weaknesses. It warns if some cards have no image. With a
    collection saved, **Only cards I don't own** prints just the proxies you need. The deck
    summary's **Not owned** figure tells you how many that is.
  - **Simulate** (Arkham) plays the deck solo many times and reports how often it passes
    tests at each difficulty, how the hand and resources hold up, and when assets and
    weaknesses turn up. See [Simulating a deck](#simulating-a-deck-arkham) below.
  - **Text list** is a plain decklist that pastes into the Proxies page or
    `tcgnecro pdf --deck`.
  - **JSON** downloads the deck file. **Copy** duplicates the deck. **Archive** hides it
    from your deck lists (it asks first; **Unarchive** brings it back). **Delete** asks
    first and can't be undone.
  - **Who can see this deck** (under the name): *Only me*, or *Everyone on this server*.
    Shared decks are read-only for others. They can print, export or **Copy to my
    decks**, but not change yours.
  - The deck name (top) and **Notes** (bottom) save when you leave the field.

### Simulating a deck (Arkham)

**Simulate** on an Arkham deck opens a page with settings on the left and results on the
right. Choose what spare actions go to (investigating, fighting or evading) and at what
difficulty, a treachery test each round, the chaos bag (or type one in), and how hard to
commit cards, then **Run simulation**. It plays 1,000 ten-round games in a second or two.

The results show the chance to pass each kind of test at difficulties 1–6, clues (or
damage) per game, hand size and resources by round, damage and horror taken and how often
the investigator is defeated, when each asset comes into play and when each weakness is
drawn, and which cards the simulator only counts for their icons.
The settings stay in the page address, and a **Random seed** makes runs repeatable, so
you can change a card and compare. Anyone who can see a deck can simulate it.

The simulated player follows simple fixed rules and faces one enemy attack a round at
most, not a real encounter deck: use it to compare versions of a deck, not to predict a
game.
[SIMULATOR.md](SIMULATOR.md) explains the model, and how to add effects for cards it
doesn't know yet.

### Keeping decks in sync with ArkhamDB, arkham.build, MarvelCDB and RingsDB

Decks imported from ArkhamDB, arkham.build, MarvelCDB or RingsDB stay **linked**: when the deck changes
there, the change comes here. (Below, "ArkhamDB" stands for any of them; MarvelCDB and
RingsDB decks have no experience or upgrades.)

- **What syncs:** the cards, side deck, investigator choices and campaign experience
  (shown as **XP to spend**: earned for the current upgrade, plus adjustments, minus
  what ArkhamDB counts as spent). The name follows too,
  unless you've renamed the deck here. Your notes, who can see the deck, and the deck
  itself (its address here) are never touched.
- **Upgrades are followed.** When you upgrade a deck with experience, ArkhamDB makes a
  new deck for the new version and links the two. Sync follows that chain to the newest
  version and updates your deck in place. If arkham.build's new version
  can't be read yet, your deck stays on the newest version that can.
- **When:** automatically about every hour while the server runs, whenever you click
  **Sync now** on the deck page, or with `tcgnecro decks sync`.
- **Changes made here win until you decide otherwise.** If you change the cards here,
  automatic syncing pauses for that deck and the deck page explains why. **Sync and
  replace my changes** takes ArkhamDB's version; **Stop syncing** keeps yours and
  unlinks the deck.
- **Decks imported before syncing existed** show **Keep in sync with the source**,
  which links them (replacing their cards with ArkhamDB's current version).
- **Only decks ArkhamDB shows publicly** can be synced, the same as importing: published
  decklists, and decks you've made public or shared. If a linked deck becomes private,
  the deck page shows the error and keeps the last synced version.
- **Copying a synced deck** gives you an unlinked copy, yours to change freely.
- **One-way:** changes made here never go back to ArkhamDB.

The deck list marks linked decks "synced" (with ⚠ if the last sync had a problem).

Filters are kept in the address bar, so reloading or bookmarking a builder URL keeps them.
"Reset filters" goes back to the game's defaults.

Every change is saved immediately; there is no save button.

## CLI reference

```bash
tcgnecro catalog [GAME...] [--refresh]   # load card data; --refresh re-downloads (ahlcg)
tcgnecro import FILE [--name NAME] [--game GAME]   # unzip a collection archive (.pnx/.zip) and index it
tcgnecro import-fmc FILE --prefix P [--cycle N] [--images COLLECTION [--workers N]] [--dry-run]
                                         # Arkham fan content from arkham.build as custom cards (docs/CUSTOM_CARDS.md)
tcgnecro reindex                         # rescan collection folders after adding/fixing images
tcgnecro icons [GAME]                    # packs and encounter sets with no icon (Arkham)
tcgnecro list                            # collections and image counts
tcgnecro remove NAME [--game GAME]       # delete a collection folder (--game if two games share the name)
tcgnecro pdf --game G (--deck FILE | --pack PACK) [-o out.pdf] [--page letter|a4]
             [--layout edge|gap|margin] [--cut-lines none|margins|full]
             [--double-sided] [--back-label LABEL] [--compact]
tcgnecro serve [--host H] [--port P] [--reload]
tcgnecro user list | add NAME | rename NAME NEW | admin NAME [--off] | remove NAME --decks-to NAME
tcgnecro decks sync [DECK_ID...] [--force]   # sync linked decks now; --force replaces local changes
```

`--deck -` reads the decklist from stdin.

**What `import` accepts:** a Proxy Nexus `.pnx` or any `.zip`. Inside, it looks for
`manifest.toml` and the card images either at the top of the archive or in a single
folder that holds everything (what "Compress folder" produces). Images can be in an
`images/` folder or loose next to the manifest. With no `manifest.toml`, pass `--game`
(e.g. `--game ahlcg`) and one is written for you. Files not named like card images
(`0235@core-set.png`) are skipped and listed. An archive with no card images at all is
refused rather than imported empty. The collection is named after the file, without
`.zip`/`.pnx`.

## Where your data lives

Everything is under `data/` (or the folder in `TCGNECRO_DATA`):

| Path | What | Back up? |
|---|---|---|
| `data/decks/*.json` | everyone's decks | **yes**, this is the only copy |
| `data/users.json` | profiles | **yes** |
| `data/secret.key` | session signing key | optional; losing it just signs everyone out |
| `data/collections/` | card images | yes, unless you still have the archives |
| `data/custom/` | your custom cards and packs ([CUSTOM_CARDS.md](CUSTOM_CARDS.md)), and Arkham simulator card effects (`ahlcg/sim_effects.json`, [SIMULATOR.md](SIMULATOR.md)) | **yes**, the only copy |
| `data/cache/` | downloaded card data | no, re-downloads |
| `data/index.db` | search index | no, rebuild with `catalog` + `reindex` |

Deck files are plain JSON (format documented in docs/DECKBUILDER.md), so copying
`data/decks/` to another machine moves your decks.
