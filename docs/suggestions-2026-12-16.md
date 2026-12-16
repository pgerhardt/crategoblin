# Names the cover spells out but the search missed (2026-12-16)

13 unsure rows of the Basement Books visit had the name readable on the cover, label or note.

**Why they were missed: no single cause.**

| cause | rows |
|---|---|
| the right entry was found and shown to the vision model, which picked none | 4 (Benny In Brussels, In The Midnight Hour, The Doris Day Christmas Album, Rockin' The Fillmore) |
| the words read are in other fields, or a short word differs ("del" / "de la") | 4 (Classic Willie Nelson, Valle De La Locomotora, Sleeping Beauty, California Dreamin') |
| read too little or wrongly, or the words are only in the store's note | 5 (Hit Express, Tribute To Django, the Original Master Recording, V15 Type V, Small World) |

**Not changed: the name step.** Taking an entry the vision model turned down when act and title
both match what was read would have named 0 rows right and 1 record wrong on the answer keys
(`Take The A Train`, read off a song list). So these stay questions to the owner.

**"Is it this?"** existed on Review cards without any name. It now also asks about rows that show
a name read but not found, and on the record's sheet. When the name alone settles nothing
(`Fixes._best`), `Fixes._spelled` takes the closest entry of the forgiving search whose whole name
was read on the record, that holds every long word of the title read, and that names no number
the record does not show ([name_search] spelled_words, spelled_alike).

Measured on the 15 answer keys, asking about every record as if it had no name:

| | right | wrong |
|---|---|---|
| the search's first answer, no rule, unnamed rows | 21 | 36 |
| the new rule, all rows | 43 | 8 |
| ... of which rows without a name today | 2 | 0 |
| both rules, rows without a name today | 8 | 3 |

Several of the 8 are the right show or title under another credit (Carousel, Flower Drum Song,
Gigi). 8 of the 13 rows get a suggestion; Small World's is one of several records of that name.

Nothing is saved until the owner taps Yes; the row stays unsure and the name is never filled in.
The catalog, the pipeline and stored results are unchanged, so eval and cases are unaffected.
Local catalog only, about 0.2 s a record.
