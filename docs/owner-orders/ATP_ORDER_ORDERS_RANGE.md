# ATP_ORDER_ORDERS_RANGE - My trades > Orders shows today by default, older orders by a date range (owner, 14 Dec)

Roadmap: ORD-RANGE. Status lives only in docs/ROADMAP.md. The order text calls the SLIP-ZERO order
"ATP_ORDER_exit_slippage.md"; in this repository it is ATP_ORDER_SLIP_ZERO.md.

## Order text (verbatim)

OWNER ORDER (14 Dec): My trades > Orders shows all-time numbers ("Fills 92+ / Entries 50+ / Exits 42+ / Still open 8+"). It must show TODAY by default; older orders only through a date range the user picks.
Cause (code read): OrdersV2 reads the newest trades page by page (listNewestTrades, 50 per page) and counts what it loaded, so the tiles are page-limited totals with "+", not a day's count; GET /trades has only limit / offset - no date filter.
Build:

1. GET /trades (and the counts) take a date range in IST (from / to, inclusive). A fill belongs to the day of its own time: an entry fill by entry time, an exit fill by exit time. The server returns exact counts for the range (fills, entries, exits) - no "+".
2. Orders page: a range control at the top - Today (default) | Yesterday | This week | This month | Custom (from - to date pickers); the choice stays while the user moves between tabs; the URL keeps it (?from=&to=) so a link opens the same view.
3. Tiles = exact counts for the chosen range; "Still open" = positions open now (not range-bound), labelled "Open now".
4. The fills list shows only the range, newest first, paged inside the range; empty day -> "No orders today" with a "Show yesterday" link.
5. Check the same rule on My trades > Results and Money (and the Positions "Closed today" section of ATP_ORDER_exit_slippage.md): every count names its period; none mixes all-time with today. Report what you find.
6. Day boundaries in IST, also for PAPER. Tests: range filter by entry / exit time across midnight IST; exact counts; default Today; custom range; URL keeps the range; empty day. Proof: phone 360 px + desktop screenshots - Today, a custom range, an empty day.
