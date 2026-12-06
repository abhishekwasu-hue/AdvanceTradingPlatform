"""OPT-FIT (owner order OPT-FIT v2, corrected by order 16): option structures fitted to the AMW A1 reading.

Pure modules (no database, clock or network):
- `method`: the owner's method table (direction view x IV state) and the strike placement of every structure;
- `fit`: FitInput -> FitResult (ranked structures with legs, why-lines and metrics; left-out structures with the reason);
- `vision`: the vision decision (order 16 point 6: the input) -> FitInput;
- `check`: the cross-check of the vision's recommended option trade against option_fit (order 16 point 7).

Nothing here reads a chart, adds a level of its own, sizes a position or sets a stop: direction, areas, invalidation and
projections come from the reading; lots, strike rule, spread width, IV-high threshold and the structures allowed per
days-to-expiry bucket come from the owner's settings.
"""
