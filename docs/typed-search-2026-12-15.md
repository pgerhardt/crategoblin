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

Not covered: songs on LPs (the song table holds 7-inch releases only), matrix numbers.
