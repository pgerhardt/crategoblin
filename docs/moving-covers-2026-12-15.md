# Covers that never hold still (2026-12-15)

Cutting takes a picture only where the view stands still for a moment. A cover moved all the time
it is in view got none, so the record was missing from the list without a trace.

**How often.** 15 videos have 141 stretches of 0.8 s or more without a picture. All were looked at
by eye: 2 hold an LP that is listed nowhere, 1 a language-course CD among the 45s (IMG_5965
0:20.7), the rest the record before or after, or the empty crate. Looking at shorter stretches too
(from 0.35 s, 757 frames) found one more LP.

| video | at | record | in the answer key |
|---|---|---|---|
| IMG_5926 | 0:49-0:50 | Spanish Guitar Music | yes |
| IMG_5922 | 0:28.3 | Roger Williams, "Country ..." | no |
| IMG_5926 | 1:45.4 | Mantovani, All Time Greatest Hits | no |
| 283205C9 | 0:34.5 | 25 Most Beloved Melodies (older stills only) | yes |

**What is done.** Cutting also saves the sharpest frames between the cuts (`segment.moving`,
`moving.json`). `identify/moving.py` keeps a frame only when a printed cover stands at the front,
a title is read on it, the local model sees another record than on the listed ones within 3 s, and
less than half the words read belong to those. A name is kept only when as sure as a glimpse's;
otherwise the row says "seen, not named" with what it may say. The paid model is not asked.

**Result** (11 LP videos, both sets of stills):

| | fresh stills | older stills |
|---|---|---|
| frames looked at | 229 | 227 |
| rows added | 3 | 4 |
| real missed records | 3 | 4 |
| junk or repeats | 0 | 0 |
| old rows or marks changed | 0 | 0 |

None of the added rows gets a Discogs name yet: they are listed as seen, with their still. A run of
IMG_5926 from the video itself gave the same list plus the two rows, at $0.

**Limits.** The rules were set on these same videos, so a new one may bring a repeat or two. Off
for 45s: no single was missed this way. A cover that flashes by inside a longer look at another one
is still not seen, nor is one whose title cannot be read (IMG_5926 0:16.8, a Columbia inner sleeve).

## Shorter flashes (same day, second round)

IMG_5926 1:57.4: an Andy Williams LP is in view for about 0.3 s between The Ames Brothers and The
Imperials. Stretches from 0.1 s are now looked at too (`min_gap_seconds`). One more fix was needed:
the model called it "the same record" as the empty crate after it, so an unnamed view that shows an
empty crate no longer counts as a listed record.

| | fresh stills | older stills |
|---|---|---|
| frames looked at | 748 | 742 |
| rows added (first round included) | 4 | 7 |
| real missed records | 4 | 7 |
| junk or repeats | 0 | 0 |
| old rows or marks changed | 0 | 0 |

The older stills also get back Peter Duchin, In The Duchin Manner (IMG_5926 0:36.2) and Sonny
James, True Love's A Blessing (IMG_5922 0:27.5), both with their Discogs entry; the fresh stills had
them.

Tried and dropped: not believing "the same record" when the title read shares no word with the
record next to it. It added 9 junk or repeat rows and no record.

**Time.** The first version of these notes said 1 to 12 s per video; that was measured with the
answers already stored and is wrong. Without stored answers, on 4 videos: 47 to 124 s as first
written for the short flashes, 29 to 76 s now that the title is read first (for most frames that one question
settles it). The reading runs while the paid step waits for the network, which hides part of it.
Colour signatures cannot replace it: a limit that skips a third of the frames loses two records.

## "Not named yet" rows in the existing crates (pmg's yes, 2026-12-15 13:44Z)

94 rows were added to 20 crates after the rows already there; 65 show in Review, the rest are in
second copies of the same videos. No older row, verdict or mark changed. Backup and `undo.py`:
`data/unnamed-backup-20261215-064805/`. Review has a "Not named yet" list (`/review?show=unnamed`),
in crate and video order, with the whole still first.

"Name it" on such a card fills in what the app read off the cover ("may say: ...") and searches the
local catalog at once. On the 56 waiting rows with a reading: 25 have an entry that fits all of it,
25 only one with a similar title, 6 only the artist; the last two kinds stand under their own
headings. Opening the box saves nothing (before, the tap itself stored "wrong" and the card was
gone on the next load); a match or one of the four choices does.

## The LPs that flashed by, added to the existing crates (pmg: "all defaults", 2026-12-15 16:35Z)

Six rows, "Not named yet", each with its own still, looked at by eye: IMG_5922 0:27.5 (Sonny James) and
0:28.3 (Roger Williams); IMG_5926 0:36.2 (Peter Duchin), 0:50.1 (Spanish Guitar Music), 1:45.4 (Mantovani)
and 1:57.6 (Andy Williams). Every copy of the two videos has them (five crates). No older row changed.
Backup and `undo.py`: `data/flashby-backup-20261215-*/`. To take out the 94 rows of this morning as
well, run this undo first: the older one leaves a file alone that has changed since.
