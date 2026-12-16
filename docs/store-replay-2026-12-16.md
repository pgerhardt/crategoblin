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
- After closing, each crate's quick steps (dividers, names for rows without one: half a minute)
  run for every crate before any crate's cover checks (over 8 minutes a crate with empty caches).

## Finds: when the phone said so

The four finds of the day's final lists, after every check, and what the two runs showed.

| find | before | after |
|---|---|---|
| Ella Fitzgerald, Cole Porter Song Book (4, 0:47; shop $40, a pressing to check) | 96 s after the still, then cut off the list | 117 s, stays with the list fix |
| Steely Dan, Gold (9, 2:08, $10.75) | 16 minutes | 6 minutes (its quick price was $7, so it waited its turn) |
| This Is Clarence Carter (8, 1:14, $10, a pressing to check) | not in 17 minutes (unsure) | 86 s |
| Ry Cooder (7, 1:38, $1.92, a pressing to check) | not (unsure) | not: compared at once, but this still does not settle the album; the video's 1:36 did |

Shown as a find and not one in the final lists: Black Pumas, Chronicles Of A Diamond ($10 exactly;
both runs), The Yardbirds' Greatest Hits ($9.68, a set; after 22 minutes before, 54 s now),
Dusty Springfield, Just Dusty (before only, gone 90 s later), Foreign Tongues ($28; after only: the
shop's $35 sticker is cut off at the edge of the one still the phone sent; the video has it).

"After" is the full replay for crates 4 and 8, the short one (crates 7 and 9 again, with the last
fixes and empty caches) for 7 and 9.

Final lists, full replays: 581 of 635 rows the same; the rest are stills of one record kept
under another second, and names that differ from run to run. Sure names lost for good: one, a
cover whose act and title were read the wrong way round that time (A Winter's Solstice, 8 0:11);
Pinocchio (9 2:23) keeps its name but stays unsure. Gained: Spitfire, By The Light Of The Moon,
Seconds Of Pleasure, Don't Look Back, all from comparing covers early.

## The 60 open Basement Books records (52 unsure, 8 unnamed), by eye

| cause | rows |
|---|---|
| Cover half hidden or only the act readable; nothing in the picture says which album | 26 |
| Right name shown, the cover picture could not confirm it, so it stays unsure | 16 |
| The cover, label or note spells it, the catalog lookup missed it | 13 |
| Wrong album shown (Sticky Fingers 3 1:31, Sgt. Pepper 4 5:09, Bay City Rollers twice, For Real 8 1:31) | 5 |

Tried, not switched on:

- Lower cover-match bar (20 to 12 points): 24 more right albums pass, but so do 29 wrong ones (19 now).
- "Act and title both legible on the cover ends the doubt": settles 12 of 118 unsure rows in all lists
  (6 of these 60), 5 chance errors in 38,280 pairs, 2 doubtful. Needs pmg's yes: the words may come
  off the shop's note, and notes never name a record.
- The forgiving search of Review for names the catalog lookup missed: 25 such rows in all lists, about
  half get the right album first. Good as a suggestion to tap, not as a name.

Next for the 26: more than one still per record from the phone when a cover is cut off or its
sticker runs off the edge. The video had the better moment for Ry Cooder and Foreign Tongues.

Paid lookups: none.
