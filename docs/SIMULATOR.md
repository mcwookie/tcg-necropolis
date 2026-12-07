# Deck simulator (Arkham Horror)

The simulator plays an Arkham deck solo thousands of times and tells you how often it
passes the tests you care about, how its hand and resources hold up, how much damage and
horror it takes (and how often the investigator is defeated), when its assets come into
play and when its weaknesses show up. It's a Monte Carlo simulation: one game
tells you little, but a thousand games played the same way show the deck's tendencies.

Open a deck and press **Simulate** (next to **Print proxies**). Anyone who can see a
deck can simulate it; nothing about the deck changes.

Use it to **compare decks**: pick another deck in **Compare with** and both run with
the same settings and seed, side by side (see [Comparing two decks](#comparing-two-decks)).
The simulated player follows fixed rules and doesn't face a real scenario, so treat the
figures as a measuring stick, not a forecast.

## Settings

| Setting | What it does |
|---|---|
| Compare with | Another deck of the same game you can see (yours or a shared one). Both are simulated with these settings and shown side by side. *Nothing* simulates this deck alone |
| Spend spare actions on | Investigating, fighting or evading. After playing cards and drawing or gaining resources when needed, every other action goes to this |
| Shroud / enemy fight / evade | The difficulty of those tests |
| Treachery test each round | From round 2, one test of this skill each round (the mythos phase), with its own difficulty. Committed cards are used up, as in a real game. Choose *None* to skip it |
| Chaos bag | A campaign's bag at a difficulty, or **Type my own**: tokens separated by spaces, e.g. `+1 0 0 -1 -2 -3 skull cultist auto_fail elder_sign` (`elder_thing`, `tablet` too; `tentacle` means auto-fail) |
| Skull, cultist, tablet and elder thing count as | Their effect depends on the scenario, so pick a modifier; −2 is a fair average on Standard |
| Commit cards | How hard the simulated player tries: commit cards (and spend resources on cards like Hyperawareness) until the chance of passing reaches 50% or 75%, until it's as sure as the bag allows, or never |
| Mulligan the opening hand | Redraw cards that aren't cheap assets or useful for your spare actions, once |
| Enemy health | When fighting: damage to defeat an enemy. Counts enemies defeated, and triggers cards like Evidence! |
| Actions lost per weakness drawn | A weakness's own effect isn't simulated; it costs this many actions instead |
| Enemy attacks | When an enemy attacks you in the enemy phase. *When fighting or evading* (the default): the enemy you fight or evade attacks once each round, unless you defeated or evaded one that round; never while investigating. *Every round*: the same, but also while investigating. *Never* |
| Enemy attack: damage / horror | What each attack deals (default 1 damage, 0 horror) |
| Failed treachery: damage / horror | What failing the round's treachery test deals (default nothing) |
| Show the chance to pass | Which rows the chance-to-pass table shows |
| Rounds per game, games to play | 10 rounds and 1,000 games take a second or two |
| Random seed | Any number or word. The same seed and settings give the same results, so you can compare decks fairly. Leave it empty for fresh results |

The settings are kept in the page address, so a bookmark or a shared link reruns the
same simulation.

## Reading the results

**Chance to pass.** For each kind of test and each difficulty from 1 to 6: the chance
of passing at the start of a turn, with the cards you have in play, what the commit
policy would commit from your hand at that moment, and the chaos bag. Averaged over
every turn of every game. The chance is worked out exactly from the bag rather than by
drawing one token, so it's precise even with few games. A second table shows how it
changes from round 1 to the last round as assets come into play and the hand changes.

Rows: *Investigate*, *Fight* and *Evade* use the best way you have to take that action
(your skill, a Flashlight, a .45 Automatic, Rite of Seeking...). The plain skill tests
(*Willpower test*, *Agility test*...) are treachery-style tests: only constant bonuses
apply.

**Spare actions.** Clues (or damage, or evades) per game, the share of tests passed,
and a chart of the running total by round: the line is the typical game (median) and
the shaded band the middle 80% of games. Enemies defeated and treacheries passed, when
they apply.

**Hand.** Cards in hand at the start of each turn; how often a turn starts with 0–1
cards; how often the player wanted to commit to a test but had nothing worth
committing; how often a game drew through its whole deck.

**Resources and actions.** Resources by round, how often an asset was stuck in hand for
lack of resources, and where the actions went (playing cards, drawing, gaining
resources, tests, weaknesses).

**Assets in play.** For each asset, the share of games where a copy had been played by
round 1, 3, 5 and the last round. A good way to see how reliably a key card turns up.

**Damage and horror.** The share of games where the investigator was defeated and the
typical round; the damage and horror on the investigator at the end (as a chart by
round too); how much assets soaked, how much was healed and cancelled per game; and
which assets were defeated by the damage or horror they soaked. A defeated investigator
stops playing: the figures that are averaged per turn only count turns played, and
running totals (clues, damage dealt) keep what they had.

**Weaknesses.** The share of games where each weakness had been drawn by those rounds,
and the typical round.

**How this deck was modelled.** How many of the deck's cards are fully simulated, which
ones count only for their icons, cost and slots, and any approximations (see below).

## Comparing two decks

Choose a deck in **Compare with** and run. The deck you opened is **A**, the other is
**B**. To compare two versions of one deck, copy it (**Copy** on the deck page), change
the copy, and compare the two.

Both decks use the same settings and the same random seed. If the seed box is empty, a
fresh seed is picked for the run and shown above the results, so you can type it in to
repeat it. Settings that depend on the deck (the investigator's skills, elder sign) come
from each deck.

The results have the same sections as a single run:

- headline figures become a small table: A, B and the change (B minus A);
- tables show each row twice, *· A* then *· B*, with the change in small print after
  each of B's figures. Percentages change in points (40% → 48% is *+8*);
- charts draw both decks, A in blue and B in orange, with a legend;
- rows only one deck has (its own assets or weaknesses) appear once, and a section only
  one deck has (Weaknesses, say) says so;
- notes the decks share are listed once; the rest are marked *A:* or *B:*.

The same seed doesn't make the two decks draw the same cards (their decks differ), so
some of a difference is still luck. With 1,000 games a change of a point or two in a
percentage can be noise; run more games or try another seed before trusting it.

The comparison is game-agnostic (`compare_reports` in `deckbuilder/simulate.py`), so a
future simulator for another game gets it too.

## What the simulated player does

Setup: 5 resources, permanents in play, a 5-card opening hand (weaknesses set aside and
replaced), then the mulligan. Each round:

1. **Mythos** (from round 2): the treachery test, if you chose one.
2. **Investigation**: 3 actions (more with Leo De Luca). Weaknesses drawn take their
   actions first. Then, in order of preference:
   - play an asset that fits a free slot and is affordable. Assets that help the spare
     action come first, then economy cards, then the rest. A weapon or tool that has
     run out of uses is discarded to make room. Fast assets and events don't use an
     action.
   - play an event that helps now: resources when low or when an asset is
     unaffordable, card draw when the hand is small, clues or damage that match the
     spare action.
   - heal, when you are down to a third of your health or sanity (at least 2 left), with a
     healing event or an ability like First Aid. Fast healing (Canteen) doesn't take an
     action.
   - draw a card if the hand has 0–1 cards.
   - gain a resource when an asset is at most 2 resources out of reach (using Dario
     El-Amin and the like if in play).
   - otherwise take the spare action, in the way that scores best: chance of passing
     times what success gives, less what it uses up (ammo, an event card).
3. **Enemy phase**: one enemy attack, as the *Enemy attacks* setting says. Dodge and the
   like cancel it.
4. **Upkeep**: ready everything, draw 1, gain 1 resource, discard down to 8 cards.

**Damage and horror** come from enemy attacks, failed treacheries (per the settings),
reshuffling your deck (1 horror) and your own cards (Shrivelling's symbols, Blood
Eclipse's cost). Before they land, an event like "I've had worse…" cancels them if
there are 2 or more, or if they would defeat you. Then each point goes on an asset with
health (horror: sanity) that survives it, the one with the most room first; if none
would survive, it goes on you, unless you're down to 2, when an asset takes it and is
defeated. When damage reaches the investigator's health or horror their sanity, they
are defeated and the game ends for them.

**Skill tests**: skill + constant bonuses + the ability's bonus, then commits and
resource "pumps" by the commit policy (skills first, then pumps while keeping 2
resources, then events and assets that can't be played anyway; never more than one
"Max 1 committed" card of a name; nothing if even everything wouldn't reach the
difficulty). Then a token: auto-fail fails, the elder sign uses the investigator's
printed `+N`, symbols use your setting. A test that fails by 2 or less can be saved by
Lucky! in hand. Successful investigations give a clue, attacks 1 damage, evasions an
evade, plus whatever the cards add.

## What is and isn't simulated

Simulated: drawing, resources, actions, slots, uses (ammo, charges, supplies), skill
tests with commits and the chaos bag, the effects in the card table, weaknesses costing
actions, reshuffling when the deck runs out, one enemy attack a round, damage and horror
with soak, healing and defeat, bless and curse tokens, and sealing tokens on cards.

Not simulated: more than one enemy, enemy abilities and keywords, movement and
locations, the encounter deck beyond one treachery test a round, investigator abilities
(other than the elder sign), weakness effects, other players, taboo lists, customizable
upgrades, trauma.

## Card effects

Every card counts for its skill icons (wild icons count for every skill), its cost and
its slots. That's enough for skill cards with no text, like Unexpected Courage. Cards
whose text does more get their effects from a table,
`tcgnecro/games/ahlcg/sim_effects.json`, keyed by ArkhamDB code. It has about 640
cards: weapons and tools, bonus assets, the "spend 1 resource: +1" assets, draw and
resource events, the commit-for-a-reward skills, healing, soak, cancels, and so on.
Some entries only carry a `note`, for cards whose text is about something the simulator
leaves out (deckbuilding, the campaign, parleys); those count as modelled, with the note
shown. Cards that aren't in the table are listed on the results page as counted only
for their icons, cost and slots.

Assets with printed health or sanity soak damage and horror whether or not they have an
entry.

Reprints use the original card's code (Revised Core's Machete is `01020`, the Core Set
code), because the deck builder already maps them.

### Adding or changing card effects on your server

Put a JSON file at `data/custom/ahlcg/sim_effects.json` (next to custom cards; see
[CUSTOM_CARDS.md](CUSTOM_CARDS.md)). It's laid over the bundled table:

```json
{
  "05024": {"name": "Fingerprint Kit", "counters": {"uses": 3},
            "abilities": [{"when": "action", "cost": {"use": 1, "exhaust": true},
                           "test": {"action": "investigate", "bonus": 1, "success": [{"clues": 1}]}}]},
  "90123": {"name": "My Homebrew Lantern",
            "abilities": [{"when": "constant", "if": "test.kind == 'investigate'",
                           "do": [{"skill": {"intellect": 2}}]}]},
  "01020": null
}
```

An entry replaces the bundled one for that code, `null` removes it (the card then counts
for its icons only), and codes of custom cards work too. An entry with a mistake is
skipped and named in the results page's warnings, with a "did you mean" hint for
misspelled names; the rest still load. Changes apply to the next run, with no restart.
Entries that are right for everyone belong in the bundled file; send them upstream.

Files written for the older format (keys such as `skill_bonus`, `pump`, `reactions`,
`trigger`, `commit`) still work: those entries are converted as they load, and the
warnings say how many there were. To convert a file for good, run

```bash
.venv/bin/python -m tcgnecro.games.ahlcg.sim_convert data/custom/ahlcg/sim_effects.json
```

which rewrites it in place (keep a copy if you want the old one).

### Format

Each entry is an object. `name` (the card's name) and `note` (an approximation worth
mentioning; shown in the results) are for people. The rest says what the card does:
**facts** (plain properties, like extra slots) and **abilities** (things that happen at
a moment, possibly for a cost, possibly only if a condition holds).

```json
"01087": {"name": "Flashlight", "counters": {"uses": 3},
          "abilities": [{"when": "action", "cost": {"use": 1},
                         "test": {"action": "investigate", "bonus": 2}}]},
"01030": {"name": "Magnifying Glass",
          "abilities": [{"when": "constant", "do": [{"skill": {"intellect": 1}, "if": "test.kind == 'investigate'"}]}]},
"01034": {"name": "Hyperawareness",
          "abilities": [{"when": "during_test", "if": "test.skill ?? ['intellect', 'agility']",
                         "cost": {"resources": 1}, "do": [{"boost": 1}]}]},
"01039": {"name": "Deduction",
          "abilities": [{"when": "committed", "if": "test.passed & test.kind == 'investigate'",
                         "do": [{"clues": 1}]}]},
"01022": {"name": "Evidence!",
          "abilities": [{"when": "enemy_defeated", "cost": {"play": true}, "do": [{"clues": 1}]}]}
```

**An ability** is an object with:

| Key | Meaning |
|---|---|
| `when` | The moment it applies (required; list below) |
| `if` | A condition (an expression, below); the ability is skipped when it's false |
| `cost` | What using it costs (list below). Without one, it happens on its own |
| `do` | A list of effects, carried out in order |
| `limit` | `{"per": "test", "max": 3}`: at most this many times per `test`, `turn`, `round` or `phase` |
| `test` | `action` abilities only: the skill test it makes (below) |
| `free` | `during_test` abilities: this many uses a round don't pay the cost (level 4 talents) |
| `use_for` | `action` abilities with no test: `resources` (Dario El-Amin), `heal` (First Aid) or `boost` (a `lasting` boost: Encyclopedia), so the player knows when it's worth an action |

**Moments** (`when`):

| `when` | What it is | Examples |
|---|---|---|
| `constant` | Always on while in play: bonuses (`skill`, `health`, `sanity`, `token`) | Holy Rosary, Magnifying Glass |
| `action` | An action on an asset, or an event that is a test action | Flashlight, Backstab |
| `play` | An event played for its effect | Emergency Cache |
| `enter` | The asset enters play | Laboratory Assistant |
| `round_start` | Start of the round, before your turn | Prophetic's refill |
| `turn_start` | Your turn begins | Lone Wolf, Peter Sylvestre |
| `during_test` | During a test: pay for `boost` | Hyperawareness, Fire Axe |
| `committed` | This card was committed; after the test resolves | Deduction, Opportunist |
| `after_test` | After any test passes or fails | Rabbit's Foot, "Look what I found!" |
| `token_revealed` | A chaos token was revealed (`token` names it) | Jewel of Aureolus |
| `would_fail` | A test would fail | Lucky! |
| `enemy_defeated` | After you defeat an enemy | Evidence! |
| `would_take_damage` | You're about to take damage and/or horror (`damage`, `horror`, `lethal`; after a `cancel`, `cancelled` is how much was cancelled) | "I've had worse…", Perseverance |
| `damage_taken` | After you take damage and/or horror | Jim Culver, Bandages |
| `enemy_attack` | An enemy attacks you | Dodge, Suggestion |
| `attacked` | After an enemy attack damages you | Guard Dog, Lesson Learned |
| `treachery` | The round's treachery test is about to happen | Ward of Protection |
| `card_played` | After you play another card (`played` is that card) | Heirloom of Hyperborea |
| `commit` | This card was just committed, before the token is revealed | Promise of Power |
| `before_reveal` | Just before the token is revealed: `best_of` | Grotesque Statue |
| `round_end` | The upkeep phase | Priest of Two Faiths |

**Costs** (`cost`): `actions` (default 1 for `action` abilities; 0 for fast ones like
Canteen; 2 for Sledgehammer's big swing), `resources`, `use` (uses spent from this
card), `exhaust` (once a round), `play` (an event in hand: pay its cost and discard it;
"Fast." is read from the text), `discard_self` (discard this card, as with Knife's
second ability).

**Effects** (each `do` item is an object with one of these, plus optional `if`):

| Effect | Example | Meaning |
|---|---|---|
| `resources`, `draw`, `clues`, `damage`, `actions` | `{"draw": 1}` | Gain that many (negative loses: "Watch this!"); `damage` is to the enemy, `actions` an extra action this turn |
| `heal` | `{"heal": {"either": 1}}` | Heal `damage`, `horror`, or `either` (whichever is closer to defeating you) |
| `take` | `{"take": {"horror": 1}}` | Take damage or horror |
| `skill` | `{"skill": {"intellect": 1}}` | `constant`: +1 to that skill |
| `health`, `sanity` | `{"health": 1}` | `constant`: more (or less) health or sanity |
| `token` | `{"token": {"tokens": ["skull"], "value": 1}}` | `constant`: those tokens count this much more for you (Ritual Candles). Number tokens are named `"1"` (+1), `"0"`, `"-1"`... |
| `boost` | `{"boost": 2}` | `during_test`: +2 to this test |
| `rescue` | `{"rescue": 2}` | `would_fail`: +2 to save the test (Lucky!) |
| `cancel` | `{"cancel": 2}` | `would_take_damage`: cancel up to 2 damage and horror |
| `cancel_attack`, `cancel_treachery` | `{"cancel_attack": true}` | Cancel the attack, or the treachery test |
| `refill` | `{"refill": true}` | Refill this card's uses |
| `heal_self` | `{"heal_self": {"horror": 1}}` | Heal damage or horror on this asset |
| `return_to_hand` | `{"return_to_hand": true}` | `committed`: this skill goes back to your hand |
| `discard_self`, `end_turn` | `{"end_turn": true}` | Discard this card; your turn ends |
| `lasting` | `{"lasting": {"until": "round_end", "do": [{"boost": 1}]}}` | Effects that hold for a while (below) |
| `bless`, `curse` | `{"bless": 4}` | Add bless or curse tokens to the chaos bag (Keep Faith) |
| `remove_bless`, `remove_curse` | `{"remove_curse": 2}` | Take them out of the bag |
| `release` | `{"release": 1}` | Put this many of the tokens sealed on this card back in the bag |
| `bounce`, `lose_use` | `{"bounce": true}` | This asset goes back to your hand (The Chthonian Stone); it loses that many uses |
| `cancel_token`, `flip_token`, `succeed`, `redraw` | `{"cancel_token": true}` | `would_fail`: cancel the revealed token (Counterspell), turn a negative modifier positive (Sure Gamble), succeed anyway, or reveal a new token in place of the last one (Lucky Dice) |
| `best_of` | `{"best_of": 2}` | `before_reveal`: reveal this many tokens and keep the best (Grotesque Statue) |

**Lasting effects** hold until one of their `until` moments: `next_test` (the next
skill test you start; Momentum, Will to Survive level 0), `turn_end`, `phase_end` or
`round_end`. A list means whichever comes first: Momentum's
`["next_test", "phase_end"]`. Only the investigation phase has your turn, so `turn_end`
and `phase_end` both end with it (and `phase_end` also at the end of the round). Inside
`do`, these effects can last:

| Effect | Example | Meaning |
|---|---|---|
| `skill` | `{"skill": {"combat": "horror"}}` | +N to a skill (Fight or Flight) |
| `boost` | `{"boost": 3, "if": "test.kind == 'investigate'"}` | +N to every test its `if` allows (On the Beat; the Stygian Eye with no `if`) |
| `use_skill` | `{"use_skill": {"intellect": ["combat", "agility"]}}` | Use intellect's value in place of those skills (Mind over Matter) |
| `base_to` | `{"base_to": 5, "if": "test.skill == main_skill"}` | That skill's base value becomes at least 5 (Trial by Fire) |
| `no_tokens` | `{"no_tokens": true}` | Tests reveal no chaos token (Will to Survive); can't have an `if` |

Each lasting effect's `if` is checked at each test and can read `test`; its amounts
are worked out when it starts, so Fight or Flight's X is the horror on you when you
play it and Momentum's is the margin of the test it was committed to. Cards that
lower a location's shroud are written as `boost` while investigating (Matchbox,
Arcane Insight). A `during_test` ability can start one too: Keen Eye's
`[{"boost": 1}, {"lasting": {"until": "phase_end", "do": [{"skill": {"intellect": 1}}]}}]`
helps this test and the rest of the phase.

The player plays a fast event that starts a lasting effect (On the Beat, Mind over
Matter, Trial by Fire...) right before a test action, when the extra chance of passing
over the tests left in the turn (one test for `next_test`) is worth the card. It spends
an action on one like Encyclopedia when the boosted tests left are worth more than the
test it gives up. Grit Your Teeth and others played after a failed test wait until
there are actions left to use them on. The chance-to-pass table is measured at the
start of each turn, before any of these are played, so it only shows a lasting boost
that is still held then; the progress figures show the rest.

An amount can be an expression instead of a number: Spiritual Intuition boosts by
`"pick(test.traits ?? ['Spell', 'Ritual'], 2, 1)"`, and "I've had worse…" gains
`{"resources": "cancelled"}`.

**The test part** of an `action` ability:

| Key | Meaning |
|---|---|
| `action` | `investigate`, `fight` or `evade` |
| `skill` | Use this skill instead, e.g. `"willpower"`; a list means the better of them (Thieves' Kit) |
| `base` | Use this base skill value (Duke: 4) |
| `add_skill` | Add another skill's base value (Polished Cane: agility) |
| `bonus` | +N for this test |
| `success` | Effects on success, on top of the normal clue or damage: `[{"damage": 1}]` |
| `better` | `{"by": 2, "do": [{"damage": 1}]}`: instead of `success` when succeeding by at least 2 |
| `instead` | `true`: success gives only `success`, not the normal clue or damage (Burglary) |
| `damage_by_margin` | `[1, 5]`: damage equals the margin of success, within these bounds (Shotgun) |
| `retry` | `{"bonus": 1}`: on failure, test again once a round with this bonus (Old Compass) |
| `auto` | `true`: succeeds automatically, with no token and no commits (Cunning Distraction) |
| `defeat` | `true`: a successful attack defeats the enemy (Monster Slayer) |
| `tokens` | `{"skull": [{"take": {"horror": 1}}]}`: effects when that token is revealed (Shrivelling, Baseball Bat, Rite of Seeking) |
| `return_if` | Events: back to hand if this holds (Pilfer: `"test.passed & test.margin >= 2"`) |
| `keep_if` | Discarded unless this holds (Lockpicks) |
| `ready_if` | Readied again if this holds (Mariner's Compass: `"not test.passed"`) |
| `refund_use_if` | The spent use comes back if this holds (Suggestion) |
| `discard_end` | `true`: once used, discarded at the end of the round (Colt Vest Pocket) |
| `return_tokens` | `["bless"]`: revealed tokens of these kinds go back in the bag instead of leaving it (Ríastrad) |

An ability's own `do` happens when it's used, before the test: Blood Eclipse's
`{"take": {"damage": 2}}`.

**Facts** (top-level keys of the entry):

| Key | Example | Meaning |
|---|---|---|
| `counters` | `{"uses": 3}` | Starting ammo, charges, supplies... |
| `slots` | `{"ally": 1}` | Extra slots (Charisma) |
| `hand_size` | `2` | Raises the hand limit |
| `extra_actions` | `1` | Extra actions each turn (Leo De Luca) |
| `start_resources`, `opening_hand` | `1` | Permanents: extra starting resources, extra cards in the opening hand |
| `opening_play` | `true` | Put into play from the opening hand (Death • XIII) |
| `cost` | `4` | Its cost, for X-cost cards (Jenny's Twin .45s) |
| `play_actions` | `2` | Actions it takes to play (Bank Job) |
| `discard_end` | `true` | Discarded at the end of the round it's played |
| `commit_if` | `"sanity_left <= 3"` | Only commit this skill when this holds (Desperate Search; Inquiring Mind: `"test.kind == 'investigate'"`) |
| `seal` | `{"tokens": ["1", "elder_sign"]}` | Seal a token when it enters play (below) |
| `keep_cost` | `{"when": "turn_end", "resources": 1}` | Pay this at `turn_start`, `turn_end` or `round_start` (`resources` and/or `use`), or it's discarded (Protective Incantation) |
| `empty` | `"discard"` | When its last use is spent, it's discarded (or goes back to your `hand`) |
| `icons` | `{"from": {"combat": "agility"}}` | Icons equal to a skill (Defensive Stance; `{"wild": "lowest_other"}` for Savant). Also `when` (`{"investigate": 2}` or `{"any": 2}` extra wild icons: Gumption), `traits` (`{"traits": ["Item"], "wild": 2}`: Armed to the Teeth), `per_damage` (one wild icon per this much damage on you: Rough), `add` (icons from expressions, which can be negative: Hardboiled's `{"combat": "round.attacks_passed", "wild": "round.attacks_passed"}`, Take the Initiative's `{"wild": "1 - turn.actions"}`) |

"Fast." (free to play) and "Max 1 committed per skill test." are read from the card
text and need no entry.

**Expressions** (`if`, `commit_if`, the test part's `*_if`, and amounts) use the
same operators as the deck builder's Query box ([BUILDQL.md](BUILDQL.md)): `&` (or
`and`), `|` (or `or`), `not`, `== != < <= > >=`, `??` (any of: `test.skill ??
['intellect', 'agility']`), `!??` (none of), `+ - * / %`, numbers, `'strings'`,
`true`/`false`, and `[lists]`. Functions: `min`, `max`, `abs`, `count`,
`pick(condition, a, b)`, `controls([traits])` (you control another asset with one
of these traits: Whitton Greene), and `revealed([tokens])` (how many of these tokens
this test revealed: Token of Faith). Names:

- Always: `hand` (cards in hand), `resources`, `damage`, `horror`, `health_left`,
  `sanity_left`, and for an asset `uses` and `exhausted`. `base.intellect` (and the
  other skills) is the investigator's printed skill; `main_skill` is the skill the
  spare actions use (`intellect` when they investigate). `in_turn` is true during your
  turn, and `actions_left` is how many actions you have after the current one.
- What happened this turn and this round: `turn.actions` (actions taken, counting the
  one being taken), `turn.tests`, `turn.passed`, `turn.attacks_passed`,
  `turn.evades_passed`, `turn.enemies_defeated`, `turn.defeated_health` (their
  printed health added up), `turn.cards_played`, and the same under `round.`, which
  also has `round.treacheries` (treacheries drawn this round). The turn's counts start
  at 0 in the mythos phase. Second Wind is `"if": "turn.actions == 1"` (play only as
  your first action); Pay Day gains `{"resources": "turn.actions"}` and is played as
  your last action, because it ends your turn.
- In a test: `test.kind` (`investigate`, `fight`, `evade`, `treachery`), `test.skill`,
  `test.passed`, `test.margin` (how much it passed by; negative when it failed),
  `test.source` (the card whose ability made it; compare with `self`),
  `test.traits` (that card's traits), `test.token` (the last token revealed),
  `test.revealed` (all of them, as a list), `test.difficulty`, `test.base` (the skill
  value before commits and boosts) and `test.total`.
- `bag.bless`, `bag.curse` and `bag.size` (tokens in the chaos bag now), `sealed`
  (tokens sealed on this card), `difficulty` (the test's), and `enemy.health`,
  `enemy.damage`, `enemy.horror` (the enemy you're facing).
- `token` in `token_revealed`; `played.traits`, `played.type`, `played.cost`,
  `played.name` in `card_played`; `damage`, `horror`, `lethal`, `cancelled` in
  `would_take_damage`.

Names are checked when the table loads: a misspelled name or a name used at the wrong
moment is a load error, not a silent false.

**Handlers.** A card the format can't express can name a Python function instead:
`"handler": "my_card"`, with the function in `tcgnecro/games/ahlcg/sim_handlers.py`
(see the docstring there). Only bundled code can define handlers; a server's
`sim_effects.json` can name one but can't add one. No card needs one yet.

### Bless, curse and sealing

The chaos bag changes during a game. **Bless** tokens (+2) and **curse** tokens (−2)
reveal another token as well, and leave the bag once revealed (unless the test part's
`return_tokens` keeps them). There are at most 10 of each, counting sealed ones. The
pass chances work this out exactly, without replacement, so a bag with bless tokens in
it shows in the probe table.

**Sealing** takes a token out of the bag and puts it on a card until the card leaves
play. `seal` has `tokens` (a list, or `"any"`), `except`, `max` (how many: Shield of
Faith seals up to 5 bless) and `discard_empty` (discard the card once nothing is sealed
on it). The player seals the worst token the card allows (curse first, then
auto-fail, then the lowest), or as many bless tokens as allowed:

```json
"04235": {"name": "Crystalline Elder Sign", "seal": {"tokens": ["1", "elder_sign"]}, ...},
"04031": {"name": "Protective Incantation", "seal": {"tokens": "any", "except": ["auto_fail"]},
          "keep_cost": {"when": "turn_end", "resources": 1}},
"07221": {"name": "Shield of Faith", "seal": {"tokens": ["bless"], "max": 5, "discard_empty": true},
          "abilities": [{"when": "enemy_attack", "cost": {"exhaust": true}, "if": "sealed > 0",
                         "do": [{"release": 1}, {"cancel_attack": true}]}]}
```

**Policy.** An event that only changes the bag (Keep Faith, Deep Knowledge's curses)
is played when the extra chance of passing over the next three tests, plus whatever
else it gives (cards, resources, clues, damage, healing), is worth its cost. When a
test would fail, sure fixes come first (cancelling or flipping the token, "you
succeed"), from assets and then from events in hand; a redraw (Lucky Dice, Scrape By)
is tried last, because it can fail again.

Not modelled yet: covenants, Olive McBride, Signum Crucis, Spirit of Humanity, Ward of
Radiance, Seal of the Elder Sign, Stroke of Luck, Radiant Smite, and cards that choose
which token to reveal or look at the bag; see [ROADMAP.md](ROADMAP.md).

## Chaos bags

The **Chaos bag** list comes from `tcgnecro/games/ahlcg/chaos_bags.toml`: Night of the
Zealot and The Dunwich Legacy at each difficulty. Check them against your campaign
guide; to add a campaign for everyone, add a `[[bags]]` entry there (or type the bag
in on the page).

## For developers

| File | Role |
|---|---|
| `deckbuilder/simulate.py` | Game-agnostic: `SimSetting` (form fields), `parse_settings`, the report types (`SimReport` → `SimSection` → `SimStats` / `SimTable` / `SimChart` / `SimNotes`), percentile helpers, the SVG band chart, and `compare_reports` (two reports side by side, with `delta` for the changes) |
| `deckbuilder/plugin.py` | `sim_settings(deck, pool)` (empty: no simulator, no button) and `simulate(deck, pool, values)` hooks |
| `deckbuilder/routes.py` | `GET /decks/{id}/simulate` (the page) and `GET /decks/{id}/simulate/run` (the results fragment; sets `HX-Replace-Url` so the address keeps the settings; `?vs=<deck id>` compares) |
| `deckbuilder/templates/simulate.html`, `_simulation.html` | The page and the results, rendered block by block |
| `deckbuilder/effects/` | Game-agnostic card effects core: expressions (`expr.py`), compiling entries against a game's vocabulary and running effect lists (`core.py`), the bundled-plus-server table loader (`loader.py`). See [DECKBUILDER.md](DECKBUILDER.md#card-effects-engine) |
| `games/ahlcg/sim_vocab.py` | Arkham's vocabulary: the moments, costs, effects, facts, names and functions above, with their checks |
| `games/ahlcg/simulate.py` | The Arkham engine: effects loading, cards, the chaos bag, `Run` (one game; fires the moments and applies the effects), `Stats`, the report |
| `games/ahlcg/sim_convert.py` | Converts old-format entries (the loader uses it for server files; also a CLI) |
| `games/ahlcg/sim_handlers.py` | Python handlers for cards the format can't express (none yet) |
| `games/ahlcg/sim_effects.json`, `chaos_bags.toml` | Data |

The engine's docstring is the map. In short: `Setup` holds everything fixed for one
simulation (including the bag as a table of pass chances by skill-minus-difficulty);
`Run` plays one game, round by round; `Run.plan` is the commit policy (used both for real
tests and for the probes, without changing anything); `Run.probe` records the exact pass
chances at the start of each turn; `Stats` accumulates; `build_report` turns it into
sections.

Speed: about 1.5 s for 1,000 ten-round games on a desktop CPU, in a worker thread. Runs
are capped at 5,000. Most of the time goes to the probes (each challenge × 6
difficulties × every turn).

Another game can add a simulator by implementing the two hooks and returning a
`SimReport`; the page, form and charts come for free.

Tests: `tests/test_ahlcg_simulate.py` (bag parsing and pass chances, the effects table,
its checks, old-format conversion and server overrides, damage, horror, soak, healing and
defeat, determinism, policy behaviour, comparing two decks, the web routes);
`tests/test_ahlcg_lasting.py` (lasting effects, their expiry and the boost policy, turn and
round history);
`tests/test_sim_golden.py` (38 real decks under 6 setting profiles must give exactly the
reports they gave before the effects engine was rebuilt; the fixture holds fingerprints,
and `python -m tests.sim_golden` regenerates them after an intended change);
`tests/test_effects_core.py` (the core, with a small Marvel Champions vocabulary as a
second game).
