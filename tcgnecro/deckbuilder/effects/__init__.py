"""Card effects as data, for deck simulators: the game-agnostic core.

`core` has the entry format, `Vocabulary`, checking and compiling, and
`run`; `expr` the expression language; `loader` reads a game's bundled
table with the server's overrides laid over it. docs/DECKBUILDER.md
("Card effects engine") is the guide; games/ahlcg/sim_vocab.py is the
first game to use it.
"""

from tcgnecro.deckbuilder.effects.core import (  # noqa: F401
                                               EMPTY,
                                               Ability,
                                               Compiler,
                                               Effect,
                                               Entry,
                                               Lasting,
                                               LastingEffects,
                                               Vocabulary,
                                               compile_entry,
                                               compile_table,
                                               resolve,
                                               run,
                                               summary,
                                               use,
)
from tcgnecro.deckbuilder.effects.expr import (  # noqa: F401
                                               WILD,
                                               Context,
                                               Expr,
                                               ExprError,
                                               compile_expr,
)
