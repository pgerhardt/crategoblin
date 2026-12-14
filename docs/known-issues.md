# Known issues

## A company sleeve's advertising names the record (open)

Some labels shipped LPs in printed company sleeves that advertise the label's other
albums. When the cover is turned so the sleeve shows, the frame text is the ad, and the
naming can pick an advertised album instead of the one in the sleeve.

Seen 2026-12-12, crate IMG_5962 at 0:51 and 0:58: a Colgems sleeve printed with Monkees
album ads. Both crops were named "More Of The Monkees"; the record is *Pisces, Aquarius,
Capricorn & Jones Ltd.* (Discogs master 96919), whose title the 0:58 frame reads in full.

Rules tried on 7 answer keys and not adopted:

- flag a name when the frame text also holds another LP title by the same artist: catalog
  titles such as "Greatest Hits", "I Love You" or "Delilah" turn up in frame text all the
  time, so it fired on 30+ right records;
- the same, only when both titles were read: still fired on right records (Eddy Duchin,
  Ferlin Husky, Kitty Wells, ...).

An idea to measure later: when the OCR text holds every word of a different master by the
same artist and none of the chosen title's own words, switch to that master.

## A find needs its name read on the cover (fixed by [confidence].big_claim_read)

A vision model can name a record from nothing on the cover ("Ringo" on a Horns Of Plenty
cover, crate IMG_5960 at 1:32, flagged Check pressing). A Check pressing, FLIP or price of
`big_claim_value` or more now needs a word of its name in the OCR text when the OCR read
at least `big_claim_letters` letters; otherwise it waits in "check these".

## pmg's 45s review PDF (2026-12-13)

pmg ruled 24 sightings from visit f1fb5dbe8244 (crates IMG_5964 to IMG_5967): 14 correct,
8 correct with a catalog-number fix, 4 incorrect, 1 hold. The rulings are in the keys
(notes "pmg review PDF 2026-12-13"); IMG_5964 moved from branch m18-45s-key, its unruled
draft rows kept but not scored; IMG_5965 is new, its 68 unreviewed sightings not scored.

Fixed:
- A side or matrix code taken as the catalog number (LB-2445, J-CSP 6, 9390, 47-3229-A):
  the number in the label's catalog field now wins, and a matched pressing shows its own
  Discogs number when it is close to what was read (F-53914 shows as F-55914). On the four
  crates, catalog numbers right on keyed rows went 17/50 to 30/50; one went the other way
  (C-27A shown as Discogs' C-27, the side letter dropped). Matches did not change.
- One asking price no longer gives a record a money tier ("mythic" for Faron Young's
  I Can't Dance at $50): a thin market keeps "1 copy at $50" and loses the tier colour.

Still open:
- A number read on the record underneath (row 04: AE 354 on the pink label below Tops
  45-R298). The read has no way to tell which label a number sits on.
- An EP and a single with the same songs (row 07: Coke Time EP CEP-6144X matched as the
  Just Another Polka single master). The match picks the master; the EP is another master.
- Row 11, Al Martino Merry-Go-Round: read correctly, then matched to master 900644 (no
  45 on Discogs), so no price. The 45 (release 1527554) has no master to match.
- Row 02 (Georges Tzipine, Tango, Capitol EBF-182) is not in the local catalog at all.
- Row 24, Rocking Horse "KD 14-2B": not in the catalog; prefix unverified, key unchanged.

## From pmg's forwarded review notes (2026-12-13), tallied 2026-12-14

Causes across the notes' corrections table and its 12 mismatches (each checked against its
still; eval/cases/wrong-match/notes-*.toml keeps the mismatches as open cases):

| Cause | Entries | Count | State |
|---|---|---|---|
| Catalog number misread by a digit or prefix (SA 21/81, CXS 108/185, LSP-4398/4318, ST-1247/1747, LM-1617/1817, M-157/AK-157, SS-2389/2500) | W021, W059, W060, W078, W079, W088, W140, R006, R025 | 9 | partly fixed 2026-12-14: a master match shows the number of its vinyl version one character away (rank.near_version; display only, no pressing pinned). On keyed rows 5 fixed, 0 broken; on the 19-crate replay 19 numbers change, nothing else. A prefix alone (M-157/AK-157) is not taken: mono and stereo share digits (LM-1817 / LSC 1817). A release match already did this (F-53914 / F-55914); crates ranked before 2026-12-13 11:22 still show the old read |
| Text of the box or jacket behind read as the record (a loose disc in front of a box; a back cover in front of a jacket) | W067, W068, W165 | 3 | open |
| A compilation or cast album credited to one artist when only the title was read | W018, W116, W167 | 3 | already marked unsure (no artist read: confidence 0.5); now listed, marked UNSURE |
| Catalog number taken from the sleeve behind | W071, W167 | 2 | open |
| A series or company sleeve named as an album | W006, W169 (W011 Colgems ad sleeve: a check) | 2 | fixed 2026-12-14 for series titles read alone ([vlm] series_titles: Music Treasures of the World): on the keys 3 wrong names gone, no right lost. The Colgems inner sleeve (IMG_5962 0:49) reads as a whole record (artist, title, label) and is not caught |
| An LP named as a two-song single | W170, W181 | 2 | W181 named right by the 12-14 re-run; W170 open. Tried: rejecting masters whose dump formats lack LP in LP crates: on the keys 5 right and 6 wrong such rows (the dump's format list is incomplete), so not kept |
| A composer read as the artist | W103 | 1 | open |
| One name stitched from two covers | W003 | 1 | fixed 2026-12-14 (identify/vlm.py stitched) |
| A generic self-titled pick | W143 | 1 | open (title not on the still) |

Repeats: of the notes' 34 "likely repeat" groups, 23 already show as one record across the
Dec 11 and Hillcrest visits (same Discogs entry; the two visits count as one store); the 11
apart are each a wrong name on one side, so merging by looser names would only add wrong
merges. Kept as eval/cases/repeats/notes-repeats-2026-12-13 (joined_min = 23).

## Tried 2026-12-14, not fixed (queue item 2)

- A number read on the record underneath (Tops 45-R298 / AE 354) and box or jacket text
  behind a loose disc (W067, W068, W165): the model's reading has the box's or the lower
  label's text in the same fields as a record's, with nothing marking which object it came
  from; no rule on the reading alone separates them without also dropping real box sets.
  Needs the crop (a second look at where the text sits), not a gate.
- An EP matched as the single with the same songs (Coke Time CEP-6144X): the label was
  read as "Idol Lovers / I'm Walking Behind You / CS-8141X", so neither the number nor the
  artist leads to the EP; an EP-prefix preference would not have fired.
- Names from one half of a reading (an artist alone or a title alone): measured on the
  keys, 16 right and 5 wrong artist-only names where the artist has 2+ albums, so leaving
  them unnamed would cost more than it saves. Kept as they are.

## Pressing Check flagged foreign promos (fixed 2026-12-14, [pressing] home_countries)

Woman (IMG_5965 1:05) showed "$47 or $6" from a 1966 UK Columbia promo nobody finds in a US
bin. Foreign and promo / test / misprint pressings are now long shots (docs/pressing-check.md).
Case eval/cases/pressing-link/woman-promo-long-shot.
