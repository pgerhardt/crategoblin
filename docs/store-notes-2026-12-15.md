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
