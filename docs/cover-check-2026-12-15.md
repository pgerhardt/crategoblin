# Cover check: an unsure LP settled by its cover (2026-12-15)

`identify/covercheck.py`, `[cover_check]`, **off** until the owner says yes. After pricing, each
unsure or unnamed row's still is compared with Discogs' cover of the name read, then of the closest
text matches and the act's other albums (SIFT points on one flat cover). A clear match makes the
name sure, or puts the right album in its place; no match changes nothing. Local only, $0; pictures
are fetched once and kept. This confirms or corrects a name already read. It is not the money-list
matching.

## Measured

| | matched | right | wrong |
|---|---|---|---|
| Basement Books, 7 LP crates, rehearsed on copies and priced | 60 | 60 by eye | 0 |
| LP rows the owner ruled on | 44 | 44 | 0 (1 before the `reach` rule) |
| older visits, not ruled on | 14 | 14 by eye | 0 |

- Owner's rulings: 33 of 44 names marked right were confirmed, one more went to a second Discogs
  entry of the same title, 3 unnamed ones got the owner's own album. Of 21 marked wrong, 7 went to
  another album: the one the owner gave in the 4 they had corrected, right by eye in 3; 14 stayed
  unsure.
- The one wrong match (IMG_5959 0:43, Soft Lights Warm Mood) was the record standing behind the
  front one. `reach = 0.35`: the points must go at least that far down the picture. Tuned on that
  one case; it loses no right match.
- Keyed stills, 15 videos, two sets: no right LP name lost. The answer key calls 8 and 9 LP matches
  wrong, by eye they are the album (the key has another credit or spelling). Of 85 sure rows
  compared with every album of the act, none moved to another LP (one to a
  second entry of the same title).
- **45s stay out** (`[singles.cover_check]`): of three changes two were wrong, since a company's
  labels share one design. The label comparison is theirs.

Basement Books, all nine crates: 503 rows, 134 unsure or unnamed (27%) before; 493 rows, 74 (15%)
after. 37 names confirmed (or another entry of the same title), 12 albums corrected, 11 unnamed ones
named. Ten rows join a row of the same record seconds away. Prices follow the entry: Los Lobos
$31.51 (a DJ sample) to $2.99, Nazareth $12.40 to $0.99, Boston $10 to $0.54. The Boston sticker says
"1st album"; the cover is Don't Look Back.

Not settled by it: covers with little but lettering, a box's volume number (Benny In Brussels 1 and
2 share their art), two albums with one design (Bay City Rollers), acts read wrongly.

## An artist read, the album hidden

The guess is then the album named after the act ("no title read", "name only"). 37 such LP rows, the
video copies left out: 15 confirmed by the cover, 8 were another album, 14 not settled. By eye, of
the 12 unsettled at Basement Books about 7 are wrong. Built, off (`[web] album_unread`,
`web/unread.py`): "Album not read" with the artist, the guess as "maybe the album …", on what the
cover check leaves. Display only: the name underneath, its price and the buttons stay.

## The unnamed rows at Basement Books

28 with nothing to show and 11 with words but no album. 11 are settled by the cover check. Of the
other 28: 4 are blank divider cards, 4 in crate 8 read the record behind (Ruben & The Jets) instead
of the front one, 3 are second looks at a named record, 17 are records whose name was cut off, misread
("HARD BETTS") or is not in the catalog under that title. Read from the front record only:
behind-2026-12-16.md. Dividers are left visible: hiding a record is the dearer mistake.
