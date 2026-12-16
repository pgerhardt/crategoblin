# Store notes: the shop's price and notes (2026-12-15)

pmg, at Basement Books: "All these records were sleeved and had metadata post it notes with
valuable info like sealed or promo or uk import. We should pull those Also on price".

`identify/storenote.py` reads the shop's sticker or sticky note. It is a category of its own,
apart from owner marks (`handwriting.py`, `onlabel.py`), and never names a record: it writes
`run/storenotes.json` and nothing goes back to the naming steps.

## How

The notes are small handwriting on a 1024 px picture. The text reader misses most of them at
that size, so the middle of the picture is read again enlarged: whole at 2x, then two halves
at 3x. 0.5 s a picture on GPU 0, in a thread beside the naming.

- Price: a line ending in `$` and a number. Two different prices on one picture (the record
  behind shows its note too) give none. From $100 on, two looks must agree.
- Notes: Sealed, Promo, UK import (and other countries), Reissue, First press, 180g, In
  original shrink, Poster. Sure beside a price or a grade (VG+/NM-) or alone on a note
  ("SEALED"); else "possible", since covers print PROMOTIONAL USE and the like themselves.
- A grade or a `$` with no price read: "Store note: not read".
- A record's pictures are settled together; pictures that disagree on the price give none.

## What it changes

- `rank.flip_profit` takes the shop's price as the shelf price.
- `flow.is_find`: a record that goes online for no more than the shop asks is no money find.
  It stays in its crate's list; want-list hits and Check pressing are not affected.
- `pressing.noted`: a sure import note narrows the album to that country's pressings, Promo to
  its promos. An album with no such pressing is priced as before.
- Sealed: the sold-based figure is the Mint one (`[pressing] sealed_grade`).

## Measured on Basement Books (8 crates, 874 pictures)

| | |
|---|---|
| Prices read | 250 pictures, each checked by eye: 249 right, 1 wrong ($160 for $16, now ruled out) |
| Prices missed | 41 of 77 readable ones in a random sample of 120 pictures keyed by eye first |
| Note words read | 78, checked by eye: all read right; 1 belongs to the record behind (shown as possible) |

The sample was keyed before any rule was run on it; one price the reader found had been missed
in the key ($5, behind glare) and was added. The $100 rule was written after seeing the one
error, so it is not independent evidence.

Still open: the missed half. The vision model on a close-up of the note is the next thing to
measure, when the GPU is free.

## Trial on copies of all nine Basement Books crates (2026-12-15)
Checked by eye: 407 prices read on 874 pictures, 403 right, 3 wrong, 1 unclear; of 77 written down
by hand 65 read, 12 missed, 0 wrong. Two finds go once the shop's price is known: RJD2, Since We
Last Spoke (worth $10, marked $25) and Prince, Timeless (worth $15, marked $20).
"Promo" had picked the Japanese edition for two US copies with a promo stamp (Borderline $1.99 ->
$16.44, Sea Level $2.06 -> $9.46). It now means a US pressing unless the note says import; with
none listed the price stays and the note is only shown.

## Speed
The text reader takes 0.9 s a picture (processor), the model's closer look 1.5 s (the card that
names live crates). The three live workers over the 98 stills of crate 7, caches empty:

| sticker reading | total | median batch of 6 | store prices |
|---|---|---|---|
| off | 90 s | 16.1 s | 0 |
| text only | 90 s | 15.3 s | 14 |
| text and model | 156 s | 28.2 s | 29 |

So a live crate gets the text reading while it is filmed and the closer look when it closes
(`cg storenotes`, which changes the three store fields of ranked.json and nothing else). On the nine
trial copies it gives the full run's price on every row but one, which it leaves empty. It also
fills crates that are already priced. It does not narrow a pressing by the note: a re-run does.
Label notes on 45s wait for the close as well.
