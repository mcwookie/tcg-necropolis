# TCG Necropolis

Build decks and print proxies for out-of-print card games, using your own card scans.

- **Proxies:** pick cards from packs (or paste a decklist), set how many of each, and get a print-and-play PDF. Off by default; an admin
  turns it on per person.
- **Decks:** a deck builder with per-game rules, filters and validation for every game
  here, and any deck goes straight to the proxy printer. A query box takes
  arkham.build-style BuildQL (`trait = "spell" & level >= 2`) for finer card searches.
  Each deck has a read-only page with statistics (card types, cost curve, icons,
  traits...), draw odds for the opening hand and later turns, and an Edit button that opens the builder.
- **Card viewer:** browse every card in a game, encounter cards included, with the same
  filters and no deck needed; pick any number of sets to see what's in them and print
  them as proxies.
- **Profiles:** each person signs in to their own profile and owns their decks, which
  they can keep private or share read-only with everyone on the server. On a home
  network, people pick their profile; for internet access, Cloudflare Tunnel and Access
  sign them in by email ([docs/DOCKER.md](docs/DOCKER.md)).
- **Deck simulator (Arkham):** play a deck solo a thousand times and see how often it
  passes investigate, fight, evade and treachery tests, how its hand and resources hold
  up, and when its assets and weaknesses show up, or compare two decks side by side ([docs/SIMULATOR.md](docs/SIMULATOR.md)).
- **Custom cards:** add fan-made scenarios, homebrew investigators or missing cards to
  any game, and they work like official ones ([docs/CUSTOM_CARDS.md](docs/CUSTOM_CARDS.md)).
- **Collection:** tick the packs you own, per game. The deck builder can then show only
  cards you own, and print proxies of just the cards you don't.

Based on [Proxy Nexus](https://github.com/axmccx/proxynexus-rs) by Alex McCulloch. TCG
Necropolis uses the same image naming convention and collection layout, and imports
Proxy Nexus `.pnx` collection files as-is.

| Game | Proxies | Deck builder | Card data |
|---|---|---|---|
| Arkham Horror: The Card Game (`ahlcg`) | yes | yes | ArkhamDB, downloaded and cached |
| Marvel Champions (`marvel_champions`) | yes | yes | MarvelCDB, downloaded and cached |
| Star Wars LCG (`swlcg`) | yes | yes (objective sets) | bundled JSON |
| Middle-earth CCG (`meccg`) | yes | yes (play deck, location deck, sideboard, pool) | bundled JSON |
| City of Heroes CCG (`city_of_heroes`) | yes | yes | bundled JSON |
| The Lord of the Rings: The Card Game (`lotrlcg`) | yes | yes (RingsDB import) | Hall of Beorn + RingsDB (+ DragnCards for ALeP), downloaded and cached |

## Quick start

```bash
/usr/bin/python3.12 -m venv .venv               # needs Python 3.11+
.venv/bin/pip install -e '.[dev]'
.venv/bin/tcgnecro catalog                      # load card data for every game
.venv/bin/tcgnecro import /path/to/ahlcg.pnx    # add a collection of card images
.venv/bin/tcgnecro serve                        # http://127.0.0.1:8000
```

Or with Docker: `cp deploy/env.example .env && docker compose up -d` (see
[docs/DOCKER.md](docs/DOCKER.md)).

The first person to open it creates the admin profile. Use `tcgnecro serve --host 0.0.0.0`
to reach it from other machines on your network.

**Sign-in is currently a profile picker with no passwords, so only run it on a network you
trust.** Real sign-in for internet access is planned; see
[docs/ACCOUNTS.md](docs/ACCOUNTS.md).

## Documentation

| Doc | What's in it |
|---|---|
| [docs/USAGE.md](docs/USAGE.md) | Using the web app and the CLI, decklist syntax, where data lives, backups |
| [docs/ACCOUNTS.md](docs/ACCOUNTS.md) | Profiles, sign-in, deck ownership and sharing, managing profiles |
| [docs/DECKBUILDER.md](docs/DECKBUILDER.md) | How the deck builder works: plugins, the TOML config reference, each game's rules |
| [docs/BUILDQL.md](docs/BUILDQL.md) | The deck builder's Query box: syntax, operators, each game's fields |
| [docs/SIMULATOR.md](docs/SIMULATOR.md) | The Arkham deck simulator: settings, reading results, what's modelled, adding card effects |
| [docs/DOCKER.md](docs/DOCKER.md) | Docker image and compose, HTTPS with Caddy, automatic updates from `main` |
| [docs/DEPLOY_VPS.md](docs/DEPLOY_VPS.md) | Hosting it on a rented server: HTTPS, a password gate, backups, updates |
| [docs/UPDATING_GAMES.md](docs/UPDATING_GAMES.md) | Keeping a game current: new expansions, new images, new rules |
| [docs/CUSTOM_CARDS.md](docs/CUSTOM_CARDS.md) | Adding your own cards, packs and scenarios to any game |
| [docs/ADDING_A_GAME.md](docs/ADDING_A_GAME.md) | Supporting a new game, for proxies and optionally deck building |
| [docs/ROADMAP.md](docs/ROADMAP.md) | What's left to do, known limitations, ideas |

## Where things live

```
data/                      (not in git; everything you own or download)
  collections/{game}/{name}/   card images, one folder per collection
  decks/{id}.json              your decks, one file each
  users.json                   profiles
  secret.key                   signs the session cookie
  cache/ahlcg/                 ArkhamDB card data
  index.db                     cache rebuilt from the above; safe to delete
tcgnecro/
  naming.py       image filename convention + validation
  db.py           SQLite index: schema, migrations, catalog storage
  collections.py  archive import, folder scan (reindex)
  decklist.py     decklist parsing, name resolution, printing selection
  pdf.py          page layout, cut lines, double-sided backs
  web.py          FastAPI app: Proxies page (/proxies) + mounts everything else
  home.py         the games page (/) and each game's page (/games/<id>)
  auth.py         sign-in, sessions, profile pages
  users.py        profile store (and per-profile settings such as owned packs)
  ownership.py    owned packs -> owned cards
  collection_page.py  the Collection page
  templating.py   the shared Jinja environment
  cli.py          the `tcgnecro` command
  templates/      site layout, games and game pages, Proxies, sign-in and profile pages
  static/         shared CSS, vendored htmx, logos/ (one image per game, optional)
  deckbuilder/    game-agnostic deck builder core (see docs/DECKBUILDER.md)
  games/<id>/     one package per game: catalog, card backs, optional deck builder
tests/            pytest; run with `.venv/bin/python -m pytest`
Dockerfile, compose.yaml, deploy/, .github/workflows/   container image, deployment, CI (docs/DOCKER.md)
```

## License

TCG Necropolis is free software, licensed under the **GNU Affero General Public License
v3.0** (AGPL-3.0). See [LICENSE](LICENSE).

```
Copyright (C) 2026 Brian Vogle
Portions copyright (C) Alex McCulloch and Proxy Nexus contributors
```

Parts of this program are ported from [Proxy Nexus](https://github.com/axmccx/proxynexus-rs)
by Alex McCulloch, which is licensed under AGPL-3.0. The ported parts are the
image naming convention and collection import (`naming.py`, `collections.py`),
decklist parsing and printing selection (`decklist.py`), the PDF page layout (`pdf.py`),
and the Arkham Horror catalog adapter (`games/ahlcg/__init__.py`).

Because of the AGPL, anyone you let use a running copy of this program over a network
must be able to get its source code. Pointing them to this repository satisfies that,
as long as what you run matches what's published here.

Third-party components:

- `tcgnecro/static/htmx.min.js`: [htmx](https://htmx.org) 2.0.4, BSD Zero-Clause License.
- The deck builder's query language follows [arkham.build](https://github.com/arkham-build/arkham.build)'s
  BuildQL (AGPL-3.0): its syntax, operators and Arkham field names. The implementation in
  `tcgnecro/deckbuilder/buildql.py` is independent; no arkham.build code is included.

Card artwork, including the card backs under `tcgnecro/games/*/backs/` and any card
scans, and card text are the property of their publishers (Fantasy Flight Games /
Asmodee). They are not covered by this license. Card data for Arkham Horror is
downloaded from [ArkhamDB](https://arkhamdb.com) at run time and is not part of this
repository.

The Arkham Horror icons under `tcgnecro/static/icons/ahlcg/` (chaos tokens, classes,
skills, slots, and campaign, pack and encounter set symbols) come from the icon set of
[ArkhamDivider](https://github.com/neizerth/ArkhamDivider) by neizerth, which builds on
the Arkham Cards icon font by zzorba. The symbols they depict are Fantasy Flight Games
designs. ArkhamDivider publishes no license for this set, so the icons are **not**
covered by this program's AGPL license: they are fan-made versions of the game's
symbols, included with credit. Anyone who reuses or redistributes them should check
with their makers.


The bundled card data builds on community work:

- Star Wars LCG rules fields: [swlcg-json](https://github.com/jgornick/swlcg-json),
  released into the public domain.
- Middle-earth CCG rules fields and card text: the Council of Elrond's
  [MeCCG Cards Database](https://github.com/council-of-elrond-meccg/meccg-cards-database),
  used under its terms, which ask projects to credit it (here) and to notify the Council.
- The Lord of the Rings LCG card data: [Hall of Beorn](https://hallofbeorn.com)'s card
  exports, [RingsDB](https://ringsdb.com)'s public API, and the ALeP card sheets of the
  [DragnCards LOTR plugin](https://github.com/seastan/dragncards-lotrlcg-plugin), all
  downloaded on your server, not bundled.
- City of Heroes CCG card text and stats: the
  [Unofficial Homecoming Wiki](https://homecoming.wiki)'s card pages.

### Game logos
Logos in `tcgnecro/static/logos/` are trademarks of their owners, used for identification only:
- ahlcg, marvel_champions, lotrlcg: Fantasy Flight Games (fantasyflightgames.com)
- swlcg: Star Wars: The Card Game, via starwars.fandom.com
- meccg: meccg.com
- city_of_heroes: via nobleknight.com