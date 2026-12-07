"""Python handlers for Arkham cards the effects data can't express.

An entry names one with "handler": "<name>"; the function gets
(run, card, when, ctx): the game (simulate.Run), the card (an InPlay when
it's in play, a SimCard for an event), the trigger and its context. It's
called when the card enters play, when an event is played, at the start of
each round and turn, and after each test, so it checks `when` first.

Keep this short: when the same kind of handler is needed a third time, add
the words to the vocabulary (sim_vocab.py) instead. None are needed yet.

    @VOCAB.handler("odd_card")
    def odd_card(run, card, when, ctx):
        if when == "turn_start" and run.resources < 2:
            run.resources += 1
"""

from tcgnecro.games.ahlcg.sim_vocab import VOCAB  # noqa: F401
