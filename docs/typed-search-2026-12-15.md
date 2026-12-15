# Typed search in "Name it" and Fix match (2026-12-15)

The old search needed every word, spelled right, in the release's own artist, title, label or
number. Now (web/typed.py) no word is required: each is looked for in artist, title, label,
number and 7-inch song titles; one wrong letter is forgiven; rare words count for more; a whole
catalog number in the text lists the pressings that carry it first. Each result says why.

45 confirmed records, messy text made from each (first in the list / in the list of 8):

| Text | Asked | Before | Now |
|---|---|---|---|
| artist - title | 45 | 37 / 41 | 42 / 45 |
| one typo | 45 | 4 / 5 | 41 / 45 |
| a word missing | 45 | 34 / 39 | 37 / 43 |
| extra words | 45 | 10 / 13 | 45 / 45 |
| title and label | 45 | 36 / 42 | 42 / 45 |
| other order, no "the" | 45 | 37 / 40 | 40 / 45 |
| label and number | 43 | 43 / 43 | 41 / 43 |
| song and artist (45s) | 7 | 4 / 5 | 5 / 7 |

Nothing the old search listed is lost. Middle time 0.05 s, 19 in 20 under 0.14 s, worst 0.29 s.

## Second pass, same day

A number no longer beats everything ("s-102 crosby" listed eight unrelated S-102s): it counts in
full only when other typed words fit too. Matrix and run-out numbers are looked up in
release-details.db among releases with a typed word, also on other pressings of the album. What
the app read off the card (its OCR text) orders the list but adds no result by itself to a name.

The table above did not go down on any row (label and number: 42 first, 43 listed). New rows:
artist word and number 42 first / 43 listed of 43; artist word and matrix 14 / 14 of 17; one title
word and the label 14 / 27 of 45 (a word such as "Hits" with "RCA Victor" fits hundreds).

Entries with the same name get a block with what differs (web/alike.py, from Discogs, cached) and
their pictures (data/art/entries). The confirm box sits under the tapped row with label, number,
country, year, matrix and the release link.

Not covered: songs on LPs (the song table holds 7-inch releases only).

## Entries that read the same (second version, same day)

The first version said too much, some of it twice, and needed a second tap. Now: one line for
the group, then per entry its photo beside the owner's still, one difference in normal case,
the matrix text, have / want / lowest, a link and "Use this one". "Can't tell" comes once, at
the end.

`web/beside.py` finds the entry photo of the same side by matching print and warps the still
onto it, so both stand upright at the same size. It then reads the codes off both and says where
they sit. Decca ED 2001 (IMG_5964, 0:09): release 11941887 agrees on 347 print points and has the
codes where the still has them; 8939276 agrees on 310 and has them the other way round. It marks
the entry that fits and never picks one. Below [name_search] same_side points it shows the
entry's first photo and the still as it is.
