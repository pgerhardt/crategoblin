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
