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
