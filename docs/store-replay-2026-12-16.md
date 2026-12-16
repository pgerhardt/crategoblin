# What the phone shows in the store: the nine Basement Books crates replayed (2026-12-16)

pmg's verdict on the first live day was that the experience isn't there: film a crate, get told
the bangers. The nine crates were sent again as live crates to a copy of the app, stills in
filming order at filming pace, with empty Discogs, reading and picture caches; crates overlap
in time as they did on the day (1,673 s from first to last).

Two runs: the app as it was (652dd21) and with `[live] rough_first` and `check_first`.

| | before | after |
|---|---|---|
| still arrives to name, median / worst tenth | 8 s / 219 s | 8 s / 27 s |
| still arrives to a price, median / worst tenth | 125 s / 1,306 s | 21 s / 62 s |
| priced within 30 / 60 / 120 s | 5 / 25 / 50 % | 71 / 89 / 92 % |
| crate ends: rows / unsure / no price yet | 479 / 321 / 173 | 555 / 287 / 38 |
| one minute later | 525 / 342 / 186 | 617 / 279 / 4 |
| five minutes later | 525 / 342 / 186 | 615 / 273 / 0 |

Counts are of whole lists (the phone gets the first 60 priced rows). A first price counts as a
price; "before" a row that missed its turn had none until all filming was over, because the
full price of a record takes several Discogs requests and the allowance is 60 a minute.

## What changed

- Every record gets a quick price (one request) before any gets its full one; batches whose quick
  price could make a find go next, then the rest.
- A quick price is printed with "~". One that would make a find is not printed: the row says
  "checking…" until its full price is in. Most come down (Hard Labor $74.74 to $0.99, In The Can
  $25.64 to $4.17, Songs In The Key Of Life $39.99 to $0.95). It is never a find or an alert.
- A possible find has its cover compared and its shop note read before it is shown as one.
- Finds lead the phone's list and are never cut off: Ella Fitzgerald's Cole Porter Song Book, a
  pressing to check that lists at $2.55, fell off the 60 dearest as soon as crate 4 was priced.
- Naming workers are capped at two memory arenas (shipped ahead, main 6edd4e8): they grew to 5.5
  to 7 GB each in nine minutes of filming, and the box ran out of memory in two earlier replays.
  Now flat at about 2.4 GB over the whole 28 minutes.
