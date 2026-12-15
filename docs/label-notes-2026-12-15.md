# What is on the label: stickers, writing, stamps (2026-12-15)

Discogs sellers flag a sticker or writing on a record's label. The record's sheet now says so
in one quiet line, "On the label: sticker and writing", beside the close-up it was seen in.
45s only. It is not a grade; names, prices, tiers and lists do not move.

`identify/onlabel.py`: the label is cut out and its centre hole painted over, the local model
lists what was added (two wordings), and each place is cut out and asked about again. Both
looks must find something. Answers sit in `run/onlabel.json` beside the results. What a
sticker says is often a person's name: it is not kept there, and never shown as text.

## Measured

146 singles in IMG_5963 to 5967, marked by eye (38 with something on the label).

| | found | flagged though clean |
|---|---|---|
| the picture each record is shown with | 34 of 38 | 0 of 108 |
| two other frames of the same labels (127 singles) | 27 of 34 | 0 of 160 pictures |

- The questions were adjusted on the first set. The second is other frames of the same
  records, not new records: the next stack of 45s is the first real test.
- Three of the 38 were missed by eye and found by the model, so "clean" is by eye too.
- Missed: faint pencil or pen (IMG_5965 1:02, IMG_5967 0:26 and 0:40), pen across yellow
  print (IMG_5964 0:03).
- Stamps: none in these crates, so nothing is known about them. Both looks must say "stamp".
- About 1.1 s a label, two at a time. `cg onlabel RUN...` does finished crates; new ones get
  it while they are named (`[singles.vlm] on_label`, on since the store trip of this day ended).

## Found on the way

- Through the hole: five of the first seven false flags were the record underneath, its
  sticker and all. `labelcrop.filled` does not paint a picture already in `labels/`.
- `labelcrop.find` took the hole for the label four times in 146 (IMG_5964 1:23, IMG_5965
  0:32 and 1:15, IMG_5967 0:02): its circle is 0.39 to 0.45 of the crate's usual label, real
  ones 0.74 or more. Fixed here only. The catalog number is read from the same cut, so the
  same fix may help naming: to be measured on both sets of stills first.
- LP covers: not for them. Price stickers on the sleeve in front, the printed sleeve sticker
  and the store's tags were all flagged.
