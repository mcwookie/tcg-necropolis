# Roadmap and known limitations

What exists today is a usable first version. This list is roughly in priority order
within each section. "Size" is a rough guess: S = an hour or two, M = a session,
L = several sessions.

## Deck builder: Arkham rules

| Item | Size | Notes |
|---|---|---|
| Taboo lists: customizable changes | S | Taboo lists are applied (picker, XP, forbidden cards, text, investigator deckbuilding). Their `customization_options` changes wait for customizable cards (next row) |
| Customizable cards | M | `customization_options` exist on 16 cards. XP comes from checked boxes, stored in deck meta (check how ArkhamDB encodes them before choosing keys). Currently they count as their printed XP (0) |
| Parallel investigators | M | ArkhamDB's `alternate_front` / `alternate_back` meta picks which side's deckbuilding applies. Today parallel versions are separate investigators |
| Side deck / upgrades / campaign XP | M | `side_slots` is stored but not shown. Deck versions and "XP available" are the core of campaign play |
| `base_level` (Subject 5U-21) | S | Read, but not applied |
| Bonded cards | S | Excluded from the pool. Could be listed under their parent and printed with it |
| Owned quantities | S | Collections record packs, not copies. Two Core Sets, or a pack whose card you own only one copy of, aren't distinguished yet |
| Random weakness draw from owned packs | S | The draw uses every basic weakness; arkham.build limits it to your collection |

## Accounts (next steps toward internet access)

Done: profiles, deck ownership, private/shared decks, a profile picker sign-in,
Cloudflare Access sign-in with a Cloudflare Tunnel service for internet access, and the
AGPL source link. See [ACCOUNTS.md](ACCOUNTS.md).

| Item | Size | Notes |
|---|---|---|
| In-app Google/GitHub sign-in | M | For setups without Cloudflare (Authlib, a guest list mapped through `User.identities`). Cloudflare Access sign-in is done |
| Limit concurrent PDF builds per user | S | PDF generation is CPU-heavy |
| Per-profile settings | S each | Owned packs are done (Collection page). Still to do: default filters, default print options |
| Share a deck by link | S | A "public link" visibility for people without a profile |
| Profile management in the web UI | S | Rename/remove/promote are CLI-only for now |

## Deck builder: features

Deck sync with ArkhamDB and arkham.build is done (one-way, following upgrades; see USAGE.md). Still open:

| Item | Size | Notes |
|---|---|---|
| Sync private ArkhamDB decks | M | ArkhamDB's OAuth API reads private decks, but needs a registered OAuth client and a sign-in to ArkhamDB per user |
| Show what a sync changed | S | A card-by-card diff ("+2 Machete, −1 Flashlight") in the sync message |


| Item | Size | Notes |
|---|---|---|
| Export to ArkhamDB format (two-way sync) | S–M | ArkhamDB has no public upload API, but its text/JSON import formats are documented |
| Deck charts | S | Cost curve, class split, skill icons; see arkham.build |
| Card list virtualization | M | "Show more" pages of 100 are fine for ~1,500 cards; a bigger game might want infinite scroll |
| Live updates across tabs | M | Edits are safe across tabs, but a second tab only shows them after reload. Server-sent events would fix it |
| Undo | S | Keep the last N `slots` states in deck meta |

## Deck simulator (Arkham)

Done: solo Monte Carlo runs with a fixed policy, exact chance-to-pass probes, hand,
resource, asset and weakness reports, an effects table (~640 cards) that servers can
extend, typed-in chaos bags, comparing two decks side by side, one enemy attack a round
with damage, horror, soak, healing and defeat, lasting effects ("until the end of the
round"), "this turn / this round" conditions, and bless, curse and sealing in the chaos bag. Card effects run on a game-agnostic
engine (`deckbuilder/effects/`: triggers, conditions, costs, effect lists) that another
game's simulator can reuse. See [SIMULATOR.md](SIMULATOR.md).

| Item | Size | Notes |
|---|---|---|
| More card effects | ongoing | Add the most-played cards of each cycle to `sim_effects.json`. The results page lists a deck's unmodelled cards, which shows what's missing |
| Investigator abilities | M | A per-investigator effects entry (Roland's clue on defeat, Daisy's extra Tome action...). Same format, keyed by investigator code |
| Chaos bag cards left | M | Covenants, Olive McBride, Signum Crucis, Spirit of Humanity, Ward of Radiance, Seal of the Elder Sign, Stroke of Luck, Radiant Smite, and cards that pick or look at tokens need choices the engine doesn't make yet. Bulwark, Misdirection and Shield of Faith are played even when there's nothing to cancel |
| More chaos bags | S | Only Night of the Zealot and The Dunwich Legacy are listed; typed-in bags cover the rest |
| More of the encounter deck | L | Several enemies, enemy keywords (retaliate, hunter), engaging and attacks of opportunity, movement between locations. One enemy attack a round and damage/horror are done |
| Card effects that need more engine | M | About 240 cards that looked table-only need things the format can't say yet: conditional icons (Curiosity, Able Bodied), playing assets at a discount (Prestidigitation), retrying tests (Live and Learn). About 14 lasting-effect cards also need another feature (attachments: Iron Sights; "your next attack with this asset": One in the Chamber, Snipe; flipping: Discipline) and about 20 work on enemies (Stealth, Mind Wipe, Ethereal Form) |
| Multiplayer | L | Other investigators committing cards and sharing work |
| Smarter policy | M | E.g. hold resources for a key asset, play around weaknesses. Each change shifts every figure, so keep the default simple and offer others as settings |
| Marvel Champions simulator | L | The effects core was checked against 13 Marvel cards on paper (design doc); it needs a Marvel vocabulary, a game loop (villain, schemes, hero/alter-ego) and a policy |
| Background runs with progress | S | Fine at today's speed (~1.5 s for 1,000 games); worth it if runs grow |

## More games

| Game | Size | Notes |
|---|---|---|
| Marvel Champions deck builder: "current" format, campaign cards | S | Done otherwise. MarvelCDB's current format drops `pack_legacy` packs; campaign mode would allow a campaign's player cards behind a toggle |
| LotR LCG, AGoT 1st/2nd, Netrunner, L5R, Warhammer, Call of Cthulhu | S each for proxies | Port upstream's adapters. Deck builders are M each, since each game builds decks differently (see docs/DECKBUILDER.md) |
| SWLCG deck builder: Balance of the Force | S | Done for standard play. Balance of the Force's multiplayer objectives (outside numbered sets) aren't offered |
| MECCG deck builder: remaining rules | S | Done otherwise. Not checked: 10 extra sideboard cards vs Fallen-wizards, the Fallen-wizard split for hazards played as resources, the starting-company draft |
| City of Heroes deck builder: Limited format | S | Constructed is done. Limited (506.3) would need the packs opened |

## Proxies

| Item | Size | Notes |
|---|---|---|
| MakePlayingCards (MPC) zip export | M | Upstream's `mpc.rs`: bleed generation by edge extension, MPC's pixel sizes |
| Bleed print layout | S–M | Port `print_prep.rs` (`add_uniform_bleed_border`) |
| Upscaling | M | Deferred by choice. onnxruntime + the same Real-ESRGAN model; slow on CPU, so offline pre-upscaling may be better |
| Background PDF jobs with progress | S | Big sets take ~30 s in a single request today |
| Per-scan rotation overrides | S | Landscape cards display upright by a per-game rule (Arkham investigators/acts/agendas). If a scan is ever stored turned the other way, a `rotations.toml` in the collection folder plus a rotate button in the viewer would fix it |

## Data and housekeeping

- **Unmatched images in the AHLCG collection.** 313 images (174 card codes) in
  `ahlcg.pnx` don't match a catalog card. Most look like cards ArkhamDB marks `hidden`,
  which upstream also drops. Worth a look to see if any are real cards worth surfacing.
- **Title normalization** uses NFKD + ASCII instead of upstream's `deunicode`. Rare
  characters (ß, æ) can normalize differently.
- **Card back artwork** in `games/*/backs/` is publisher art. Decide whether it belongs in a
  public repo; the app runs without it (blank backs).
- **ArkhamDB etiquette:** card data is fetched only on `catalog --refresh` and cached;
  imports hit the API once per deck. Keep it that way. Don't add per-request API calls.

## Design decisions worth revisiting

- **HTMX over a JavaScript framework.** Kept the code in Python. Every filter change is a
  round trip (fine on a LAN, ~15 ms server time). If it ever feels slow, send the pool to
  the browser as JSON and filter there, keeping validation server-side.
- **Rules in Python, look-and-feel in TOML.** Moving more into TOML (e.g. simple deck size
  / copy limits) would let simple games skip Python entirely. That's worth doing when the
  second deck builder game arrives and shows which rules are truly common.
- **Decks as JSON files.** Simple and portable. Revisit if multi-user features need queries
  across decks.
