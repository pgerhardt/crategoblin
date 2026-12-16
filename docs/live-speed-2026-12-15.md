# Live names ahead of live prices (2026-12-15)

Nine live crates in one store session, 880 stills, 12:47 to 13:26 MST. Seconds, median / worst
tenth, from the server's own files:

| step | median | worst tenth |
|---|---|---|
| filmed to arrived here (weak signal, the line shared with videos) | 497 | 1,242 |
| arrived to a worker taking it | 171 | 2,120 |
| read to its name written (waited for one price request) | 13 | 25 |
| name written to price in | 32 | 166 |
| arrived to its name on the phone | 228 | 2,324 |

The line grew all session: crate 1's names took 18 s, crate 9's 42 minutes. Each of the three
workers named a few stills and then priced them, and Discogs allows 60 requests a minute, about
two a still; so stills waited for other records' prices. A closed crate's extras (about 200
requests) took from the same allowance.

## Changed

- Names are written before any price is waited for (live-names-first; live since 17:03, after
  the session).
- Three processes name, three others price ([live] `pricers`). A named batch is put down as
  unpriced in live/state.json and shows "…" on the phone until its price is in; a restart
  picks it up. If pricing keeps failing the name is listed without a price.
- A closed crate's extras wait until no live crate has a still to name or price.

Today's real arrivals and lookups through both queues (simulated, reading 2 s + 0.5 s a still):

| | name, median | worst tenth | price, median | worst tenth |
|---|---|---|---|---|
| as it ran | 274 | 1,759 | 326 | 1,831 |
| now | 3 | 6 | 62 | 324 |

60 of crate 2's stills with the real programs at four times the filming speed (prices from the
cache): names 2.2 s median, 5.2 s worst tenth; the same 48 rows, one standing at its second view
(two views in one batch).

## What is left

The wait is now the trip from the phone: 497 s median. Stills before video, so that a still
never waits behind a video piece, is written in the app and needs a build. Smaller files were
tried at the phone's size, local names only, four keyed videos: 150 to 170 KB a still 181 right and
3 wrong; 58 to 70 KB 177 right and 4 wrong. Left as it is.
