# A second picture of a live record, and near-finds priced first (2026-12-16)

## What the phone and the server say to each other

- `GET /api/live/crates/{id}` has an optional list `want`: `{"seq": 12, "why": "cover cut off at
  the top"}`, one entry per record a second picture could help. An entry stays until its spare is
  here or the crate closes. No list, nothing to send.
- `why` is one of: "cover cut off at the top / side / bottom", "title not read", "cover not read",
  "price sticker cut off", "price sticker not read".
- `POST /api/live/crates/{id}/stills?seq=12&t=34.5&sharp=812&alt=1`, JPEG body, no X-CG-Text: the
  spare of still 12. Answer 200 `{"ok": true, "new": true}` once it is on disk; `new` is false for
  one that is here already. Taken also when nothing needs it any more and after the crate closed
  (kept, not read).
- Each record has an optional `seq` (its still's), and `checking: true` while a possible find is
  being looked at (`find` is false until that is over).
- A phone that never sends `alt` sees the same answers as before plus fields it does not read.

Code: `web/spare.py`. `[live] second_still = false` turns the asking off.

## What a spare may change

It is read like any still, after every first picture waiting. Records pass quickly, so a spare can
show the neighbour; the rules come from reading a stand-in spare for every live still of the nine
Basement Books crates, cut from their videos the way the phone picks it (710 of 880 had one):

- **The name must be all there in print** (`spelled`): every telling word of the act and the title,
  and a title that says more than the act. 90 sure names came back, 5 of them wrong (Joe Stereo for
  a Vanguard LP, The Christmas Strings for Jackie Gleason, Sing Along With Mitch for the Holiday
  one, Mom's Apple Pie for its #2, Mike Curb for the Disneyland record). The test refuses all 5,
  and 18 right ones.
- **A row makes room only for its own record** (`same_record`): a word of the title in common. The
  act alone is not enough: The Innocent Age would have gone for Windows And Walls. Otherwise the
  spare's record is listed as one more, unless its own picture named it already (42 times).
- **A price only off the record's own sticker** (`own_sticker`): the name at the price's height.
  Tarkus's $16 showed behind A Winter's Solstice, a $3 record.
- A sure name never changes, nor does a row the owner said something about.

Measured: 485 of the 880 stills would be asked for; 106 of them have no spare (the cover was still
or gone within 0.3 s). 21 records get a sure name while filming that they had not (9 rows settled,
12 listed as one more), all right; 6 prices read, all right. Of the 26 covers still half hidden
today none is fixed, nor is Ry Cooder's, and Foreign Tongues has no second frame: what hides them
is there in every frame.

Spares never hold up the next record: they are read two at a time
(`second_batch`) and only while no picture of any crate is being read, so mostly in the pauses and
right after the crate. Read beside first pictures they cost those 2 to 5 seconds in the replay.

A crate that is over waits `second_wait` seconds for the spares it asked for, only when its phone
has sent one before.

## Near-finds

Quick prices against full ones, every row of the nine Basement Books crates (replay "new"):

| quick price | rows | full price $10 or more |
|---|---|---|
| $10 and up | 43 | 11 |
| $7 to $10 | 14 | 1 (Steely Dan, Gold: $7.00, then $10.75) |
| $5 to $7 | 29 | 0 |
| under $5 | 524 | 0 |

So `near_find = 0.7`: those 14 rows are priced right after the possible finds. The 13 that stay
under $10 cost the others a short wait and are shown as what they are, "~$7": nothing says find
until the full price does.

Replay of crates 7 and 9 on their own clock, from an empty Discogs cache, before and after:

| | before | after |
|---|---|---|
| picture to name, median (worst tenth), crate 7 | 5.6 s (12.9) | 6.1 s (12.5) |
| the same, crate 9 | 5.8 s (10.3) | 6.3 s (11.1) |
| Steely Dan, Gold, shown as a find | 380 s | 191 s (two earlier tries: 237, 314) |
| Foreign Tongues | 145 s | 92 s (195, 176) |
| Black Pumas | 115 s | 115 s (82, 236) |

The spread between tries is Discogs' limit of 60 requests a minute, shared by three pricers.

## Seen on the way, not changed

Six Christmas LPs of crate 8 carry $16 on the live list: the price on Tarkus, whose cover stands
behind them in every picture. `own_sticker` would catch them, and also an unread sticker's right
price now and then (Stormwatch, $8); using it on first pictures needs its own measurement.
