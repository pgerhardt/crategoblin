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
IMG_5926 from the video itself gave the same list plus the two rows, at $0. It adds 1 to 12 s of
local model time per video.

**Limits.** The rules were set on these same videos, so a new one may bring a repeat or two. Off
for 45s: no single was missed this way. A cover that flashes by inside a longer look at another one
is still not seen, nor is one whose title cannot be read (IMG_5926 0:16.8, a Columbia inner sleeve).
