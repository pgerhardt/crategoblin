# Overnight 2026-12-13: decisions and numbers

pmg asked to keep working on the milestones through the night without blocking on
questions. Every call made without asking is written down here, with the reason.

## 1. 45s scanning speed (branch m23-45s-speed)

Measured on tonight's five stacks (IMG_5963-5967, 4K30 H.264, 18-24 Mbit/s):
pick-to-results ~1-4 min per stack when the upload moved; the "forever" was IMG_5965's
upload paused 15 3/4 min after the phone left the Record page (fixed in m21).

Decisions:
- **Film 45s at 1080p (High Efficiency), not 720p.** Same naming as 4K on
  IMG_5964/5965 (4K 30+38 named, 1080p 34+36, 720p 22+33); segmentation 40 s -> 4-7 s;
  files ~4x smaller. 720p loses labels (small catalog numbers stop reading).
- **No pre-read dedupe of near-identical crops.** Neighbouring crops of the same single
  are rare after the m19 merge, and an image difference does not tell same from
  different singles (same 36-51, different 26-44 on a 0-255 scale): it would drop reads.
- **Labels are read by the local model while OCR runs** ([singles.vlm] read_during_ocr).
  OCR is on the CPU, the model on the GPU; they were one after the other. Cold runs:
  naming IMG_5964 125 -> 96 s, IMG_5965 118 -> 93 s; model time 51 -> 21 s and 50 -> 17 s
  (the reads are done by the time OCR ends). Names: IMG_5965 identical; IMG_5964 one
  duplicate view fewer (a second "Little Brown Jug" entry).
- **OCR at 1080p size for 4K frames: tried, dropped.** No faster (56 vs 57 s) and it
  changed three names on IMG_5965. The knob stays in the code (ocr_max_side, default off).
- **45s refine only what could reach the top 5** ([singles.two_pass] top = 5, LPs keep 20):
  IMG_5967 needs 4 full lookups instead of 9 (about 20 Discogs requests, ~20 s, fewer),
  same sure count and same total value.
- **No cover straightening for 45s** ([singles.cover] straight_thumbs = false): labels are
  round; it only spent model calls after pricing.
- **timings.json in every run folder** (worker): created, upload_done, started, finished,
  and each stage's start/end/seconds, so "that took forever" can be answered from records.
- Left: OCR is now the slowest step (~55 s per 90 s stack on the CPU: onnxruntime cannot
  load the CUDA 13 libraries). See item 6 (OCR on GPU).

## 1b. Most wanted (branch m25-most-wanted)

pmg: "filter for most wanted, I would pick this one up because of how many people want it"
(Ronnie Self, Columbia 45, $5, 365 want / 393 have).

- **Score** (price/wanted.py, [most_wanted]): `wants x min(ratio, 1.5)^2`, ratio =
  (wants+1)/(haves+1), no score under 50 wants. Squaring the ratio keeps big common hits
  down: Lionel Richie "Say You, Say Me" (1,895 want / 15,287 have) scores 29, Ronnie
  Self 315, Jefferson Airplane "Somebody To Love" (168 / 57) 378.
- **Where:** a third sort "Price · Most wanted · Good listen" on a crate's results and the
  visit's Records view, and a "Most wanted" chip in Finds (sure records from 1 want per 2
  haves). Rows in this sort show "365 want · 393 have". No Discogs requests: the counts
  are already in ranked.json, so it works on every crate already processed.
- **WANTED word** from 4 wants per 5 haves on a sure record. One-word precedence:
  WANT LIST > FLIP > PRESSING > WANTED (money first). It never sends an alert
  (is_find and push are unchanged). **Question for pmg:** should a WANTED record alert?
- **Agrees with "sells fast":** of the 11 records listed across the 22 live crates, every
  one is "sells fast" or has no hint; none is "sells slow".
- 45s use the counts the single was priced at (its master when matched to one). LPs use
  the album's counts across pressings, as Good listen does.

### Ronnie Self "0.70 · weak text match"

The label was read by OCR (ROCKY ROAD BLUES, RONNIE SELF, COLUMBIA 4-40989), but the
catalog's title is "Ain't I'm A Dog / Rocky Road Blues", and a label shows one side, so
the whole title only scored 82.8 against the 90 a sure OCR pick needs.
Fix for 45s only ([singles.confidence] side_title_ocr): an OCR pick whose label text
holds the artist and either side's title is a strong match. On IMG_5964/5965 it lifts
8 records to 1.0, all correct by the label text (Ronnie Self x2, Leroy Van Dyke, Tommy
Roe, Vaughn Monroe, Steve Lawrence, Sawyer Brown, Faron Young); none moves into or out of
"Check these" or Flip. Faron Young $50 stays in Check these (price from one listing).

## 1c. Keepers (branch m26-keepers)

pmg: musical significance and resale value are two separate measures; "I'd want
CrateGoblin to surface records like this even if they're worth practically nothing."

- **Name: Keepers** (a record you keep for the music). Separate from prices, tiers,
  FLIP and alerts; it changes none of them.
- **Score** (price/keeper.py, [keeper] and [keeper.styles] in config.toml):
  `2.0 x (vote-weighted rating - 3.7) + 0.35 x log10(1 + wants) + 0.8 x min(wants/haves,
  1.5) + 0.8 if an original period pressing (within 2 years of the album's first year)
  - 0.4 if a reissue 10+ years later + best style weight + worst style weight (Rockabilly
  +1.2, Hard Bop +1.0, Bluegrass +0.9 ... Easy Listening -1.0, Non-Music -1.0) + 0.3 x
  log10(1 + the artist's masters in the local catalog, up to 0.9) - 1.0 for a
  compilation`. The reason shown: "1957 original · rockabilly · 365 want · ★ 4.5".
- **Data:** one Discogs release read per sure record (the release itself, or the
  most-owned pressing of the album), cached and read-only; the album's first year and
  the artist's masters come from the local catalog. It runs as the last stage, after the
  list is up, so results do not wait for it (3-6 s per 45s stack, 0 s when cached).
- **Good listen now works for 45s** too: the Keepers stage fills the rating for every
  sure record that had none.
- **By eye on tonight's data:** Ronnie Self is #1 of 71 in the 45s visit, then Jefferson
  Airplane "Somebody To Love". LPs: Erroll Garner "Concert By The Sea", Ramsey Lewis "The
  In Crowd", Donovan "Barabajagal" are the top 3; Sérgio Mendes x2 and James Gang "Thirds"
  are in the top 10; easy-listening compilations and a comedy record are at the bottom.
  Weak spot: Lionel Richie "Say You, Say Me" is #3 of the 45s on wants alone (1,895).
- **Good listen vs Keepers:** kept both for now. Good listen is the rating alone; Keepers
  adds era, style and demand and orders tonight's lists differently (Good listen puts a
  1944 Glenn Miller compilation in its top 5; Keepers puts it 33rd).
  **Question for pmg:** fold Good listen into Keepers?
- **No AI note tonight**: a grounded "why it matters" line needs facts beyond what Discogs
  returns for most 45s (year, label, style), and the short reason already says those.
- **One-word rule:** no Keepers word; money words stay first (WANT LIST > FLIP >
  PRESSING > WANTED). **Question for pmg:** should a top Keeper alert, or get a word?

## 2. 45s matching and price guards (no code change)

- The label-agreement rule (m22) holds on all five 45s stacks after tonight's re-price:
  sure counts 2/30/30/8/16, unchanged by the side-title rule.
- Faron Young "I Can't Dance" $50: one copy listed, priced from it, so it stays in Check
  these with "price from one listing" and is not a Flip. A conservative "common copy"
  estimate for singles would need Discogs price suggestions (a seller-account call) or
  sold data we do not have; left as is. **Question for pmg:** show such records as
  "1 copy listed at $50" instead of a price?

## 3. Catalog cover art (branch m27-cover-art)

- Sure records show the Discogs picture of the release that stands for them (the
  release itself, or the album's most-owned pressing); Check these keep the video still,
  and a thumbs-down puts the still back. The details view shows catalog and still side
  by side (both load only when opened).
- `cg art RUN` is the last stage, after the list is up: release data from the read-only
  cache, each image downloaded once from i.discogs.com only, 1 s apart, kept under
  data/art (600 px and a 144 px thumbnail; ~85 KB per release) and served by the app at
  /art/<release> behind its sign-in. The phone never loads Discogs. [art] enabled = false
  turns it off.
- 45s: the single's own release picture (label or sleeve), as Discogs has it.
- IMG_5964: 26 covers in 30 s; by eye the pictures match the labels (Ronnie Self
  Columbia 4-40989, Tommy Roe sleeve, Leroy Van Dyke Dot ...).

## 4. Shiny (branch m28-shiny)

- Side table data/discogs/shiny.db built from the releases dump (`cg shiny-build`, vinyl
  releases with a master): Lacquer Cut By / Mastered By credits, runout text naming a
  cutter, audiophile labels, promos. The catalog is not rebuilt.
- Which names count is read from [shiny] at view time (cutters with what their runout
  shows, runout tokens, labels), so the list changes without a rebuild. Promos are off
  (most albums have one).
- A sure album with such a pressing: SHINY? word, a Shiny chip in Finds and on the visit
  page, and a details line: "cut by Robert Ludwig (look for RL in the runout): Columbia
  KCS 9914, 1969". It is a hint to check; it changes no price and sends no alert.
- **One-word precedence:** WANT LIST > FLIP > PRESSING > SHINY? > WANTED.
- Also: details say where the record sits in the crate from its time in the clip ("about
  2/3 of the way in"), M8 groundwork for finding a record again.

## 5. Live mode step 1: stills-only replay (no app work)

Simulated what a phone would send: one ~1024 px still per sighting (the sharpest frame of
each segment, downscaled) and OCR on it; local naming only (OCR + Qwen3-VL, no Claude),
then pricing; scored on all 8 LP keys. Reference: the same crops at full 4K, also local
only, and the full live pipeline (with Claude).

| key | stills right % | full-local right % | full pipeline right % |
|---|---|---|---|
| IMG_5922 | 86.0 | 86.0 | 93.0 |
| IMG_5926 | 75.5 | 77.0 | 84.9 |
| 283205C9 | 66.1 | 66.1 | 72.9 |
| IMG_5954 | 75.6 | 77.8 | 84.4 |
| IMG_5955 | 90.8 | 89.2 | 92.3 |
| IMG_5960 | 75.3 | 74.0 | 81.8 |
| IMG_5961 | 82.4 | 80.4 | 88.2 |
| IMG_5962 | 69.6 | 71.7 | 82.6 |
| mean | 77.7 | 77.8 | 85.0 |

- **A 1024 px still loses nothing** against 4K frames (77.7 vs 77.8 right; wrong 0-8.7 vs
  0-6.5). The ~7-point gap to the live app is the Claude fallback, not the still.
- **Latency per record** (40 stills from 5 keys, one at a time, private model answer
  cache, Discogs cache warm, Shiny build running on the CPU): name out median 3.4 s
  (p10 2.5, p90 7.5, max 9.3); name + price median 3.8 s (p90 7.5, max 10.7). This is an
  upper bound: each record re-opens the OCR engine and catalog (a live service keeps
  them open), and OCR ran on the CPU. An uncached price adds ~1 s per Discogs request.
- 29 of 40 stills were named locally (12 by OCR, 17 by the model); the rest would go to
  Claude (~16-18 s each today) or wait for the next still.
- Files: reports/live-step1-scoreboard.md, reports/live-step1-latency.json.

## 6. Not done tonight

- **OCR on the GPU:** onnxruntime-gpu 1.32 needs CUDA 13 runtime, cuBLAS, cuRAND and
  cuDNN 9, none of which are on the box (the driver is). No sudo is needed: the
  nvidia-*-cu13 pip packages (about 1.5 GB from PyPI) in .venv would do it. Not downloaded
  without pmg's OK. **Question for pmg:** install them?
- Monkees company-sleeve misread: not attempted (the rules tried earlier fired on right
  records; the open idea needs a measured pass on all keys).

### Shiny, checked on the built table (2,143,048 rows: 1.09M cut credits, 354k runouts, 691k promos, 6.9k audiophile labels; 185 MB)

- Right on known cases: Led Zeppelin II -> "cut by Bob Ludwig (look for RL in the
  runout): Atlantic SD 8236, 1969"; Blue Train -> Van Gelder on Blue Note BLP 1577; Aja ->
  Bernie Grundman, then the MFSL.
- Tightened after looking at the live crates: studio stamps (STERLING, TML) are on most
  70s major-label pressings, so only RL and Van Gelder/RVG count as runout tokens; "RL
  43519" style RCA catalog numbers are not Robert Ludwig; only pressings from the album's
  first 10 years count ([shiny] within_years), so a 2017 Sundazed recut does not flag the
  album.
- On tonight's 715 sure LP albums it now flags 3: The Highwaymen (Van Gelder, UA 1960),
  Al Hirt on Audio Fidelity, and one likely false hit (a 1960 UK HMV Steve Lawrence 45
  whose runout has "RL"). Rare by design.

### Monkees company-sleeve idea, measured and not adopted

"Switch to another master by the same artist when the OCR text holds all of its title's
words and none of the chosen title's": on the 8 LP keys it fires 18 times, almost all on
right names (self-titled albums such as "The Kingston Trio #16" or "Frankie Laine", song
titles printed on covers such as "Help Yourself"), and it does not fire on the Monkees
case itself. Left open in docs/known-issues.md.

## Questions for pmg (morning)

1. Should WANTED, SHINY? or a top Keeper ever send an alert? (Tonight: never.)
2. Fold Good listen into Keepers?
3. Show single-listing prices as "1 copy listed at $50" instead of a price?
4. Install the CUDA 13 / cuDNN 9 runtime from PyPI (nvidia-*-cu13, ~1.5 GB, into .venv,
   no sudo) so OCR runs on the GPU? OCR is now the slowest step (~55 s of a 90 s stack).

## 10. Find it again (branch m29-find-it, live)

A record's details now show the records before and after it in the crate (links) and a
"Find it" strip: three frames 1.5 s before, at and after its moment in the clip (made
once at 360 px from the video via crategoblin.video.decode, ~1.8 s for the first view,
cached after). With "about 1/3 of the way in" that is enough to spot it in the bin by
the records around it. Screenshot: reports/screens/find-it-390.png.

## 7a. List pictures that show no cover

Since item 3, a sure record's list picture is the catalog cover, so a mid-flip frame
only shows on unsure rows (Check these). The video crop of a record is already the one
its name was read from (the highest-confidence sighting); not changed further.

## 7b + 8. Records read clearly but missing from the list (branch m30-read-rows)

Reading the misses of the two weakest videos (283205C9 wire bins, IMG_5960) and the
short sightings in IMG_5955: the biggest cause by far is not segmentation but naming.
The crop was cut out, the local model (and Claude) read a clean artist and title ("Harry
Chapin - Cotton Patch Gospel", "The Gospelaires - Where the Roses Never Fade", "Bill
Michael - Inspirational Songs and Messages", "Up With People!"), but the catalog search
found no candidate close enough, so the crop got no name and was dropped from the list.
Many are small church/private pressings, some are not on Discogs as masters at all.

Two changes, in [read_rows]:
- `by_title`: look the title read (or a part of it, split at ":" " - " "/") up in the
  catalog; if exactly one album has that title and the OCR text shows its artist, that is
  the name ("Symphony for Soul: The Total Eclipse" read, arranged by Mort Garson ->
  The Total Eclipse, Symphony For Soul, master 727946). It is then priced as usual.
- read rows: otherwise the read itself becomes an unsure row under "Check these", no
  price, "not found on Discogs", with a "Search Discogs" link.
Both only for a clear read: the local model read it, Claude (if asked) agrees, and the
crop's OCR text shows the title and the artist. Measured first without the artist rule:
+4 wrong rows (Frank Sinatra read off a Capitol sampler, "Bowmar" the label as artist,
a "Vol. 4" the key does not have), so the artist must show too. Off for 45s (no 45s key
measured).

cg rank on copies of the 8 live LP runs (same predictions, scoreboard m30-rerank-*):

| key | found | right | wrong |
|---|---|---|---|
| IMG_5922 | 93.0 = | 93.0 = | 0.0 = |
| IMG_5926 | 88.6 -> 89.3 | 84.9 -> 85.6 | 3.6 = |
| 283205C9 | 76.3 -> 83.1 | 72.9 -> 79.7 | 3.4 = |
| IMG_5954 | 84.4 = | 84.4 = | 0.0 = |
| IMG_5955 | 92.6 = | 92.3 = | 0.0 = |
| IMG_5960 | 87.2 -> 91.0 | 81.8 -> 85.7 | 5.2 = |
| IMG_5961 | 90.6 = | 88.2 = | 3.9 = |
| IMG_5962 | 87.2 = | 82.6 = | 4.3 = |

No key worse. Up With People (IMG_5955) is not listed after all: its two readings
disagree (Claude: "The Sing-Out Musical...", local model: "Up with People!").
Remaining misses on the two weak videos: wrong reads by both models (Curly Putman read
as "Carly Putnam"), covers flipped forward (Mac Davis printed upside down), and very
short sightings (Sousa Forever!, 0.3 s) that segmentation drops: a shorter minimum
segment is being measured.

## 11. Money list spike: docs/money-list-spike.md

The list itself is feasible with a nightly read-only drip (about 12 days for all 1950-85
LP albums at 1 call/s, 4 days for a first useful list). Matching a crop to a cover by look
needs a learned image-embedding model: ORB keypoints (no download) found the right cover
for only 26-29% of crops at a usable error rate, 43% at best with many wrong. Needs pmg's
OK to download model weights.

## 12. Housekeeping

README: status, quick start, every command, and a table of what each word or sort in the
results means and which code and settings make it. CLAUDE.md: where the live app runs and
where decisions are written. Nothing removed.

## Re-pricing the live LP crates for read rows

All 17 LP jobs were re-priced through the app's own "prices" re-run so the new rows show.
Before that, each job's run.prev (which a re-run replaces) and its ranked.json were copied
to data/web/runprev-bak-20261212-2246/. Re-pricing also brings older crates up to the
current pricing rules (for example "lowest asking price over the 3 most-owned pressings"),
so some small prices moved; scores on the keys were measured on fresh re-ranks and are
unchanged apart from the gains above.

## 14. Upside-down and flipped-forward covers (branch m32-near-names, live)

Two kinds of crop end up with the "read upside down" flag: a record standing upside down
in the crate, and a cover leaning forward over the next one, whose text is upside down
on the crop (Mac Davis over "Joy Is Like The Rain"). Both were thrown away. Now, under
[read_rows] flipped:
- if both readings agree and the artist is upright on the crop, it is a clear read (its
  own upside-down lines count as its text);
- if Claude read another title that is upright on the crop, that is the record standing;
  it is named only through the catalog (one album of that title, artist as Claude read).
No new model calls: Claude already reads every crop left unnamed, and handles rotation;
a second local read of the rotated crop would mostly read the leaning cover again.
Measured (m32-flipped-*): 283205C9 79.7 -> 81.4 right (Joy Is Like The Rain); every
other key unchanged, wrong flat on all.

## 15. Near-miss artist names: measured, not adopted

The idea: when the readings agree on the title and read the artist a letter or two apart
("CELESTINO ROMERO" / "Celedonio Romero", "JOHNNY MADDUX" / "Johnny Maddox"), take the
catalog spelling if exactly one album has that title. On the 8 keys it named one record
(a Stokowski Masquerade Suite the key could not identify, so it scores as wrong) and
none of the near misses: their albums are not in the catalog at all ("The Poet of the
Guitar") or the title is shared by many ("When You're Smiling"). The code is there,
switched off ([read_rows] near_names = false). The Curly Putman case is a different
problem: the two readings disagree ("Crazy Katman" / "Carly Putnam") and the album's
title is longer than what was read.

## 16. Uploads keep going while moving around the app (branch m33-keep-uploading)

static/nav.js, on every page. While a video is being sent (window.cgUploading), a tap
on a link inside the app, a form sent or the back/forward buttons swap the page's
content in place (fetch + history.pushState) instead of loading a new page, so the page
that is sending stays alive. The sending page is kept aside; visiting it again shows it
afresh with its live parts (picker, queue of clips, 45s switch, crate list) kept as they
were, so the progress line goes on. Swapped pages' own scripts run; scripts marked
data-cg-once (tus.js, nav.js) only once. With nothing being sent, links are plain links,
exactly as before. Anything it cannot do (another site, not a page, an error) falls back
to a plain visit, where the leave-page warning still applies (reload, closing, other
sites). Locking the phone still pauses; "Paused, tap to resume" is unchanged.
Made safe to run twice or after a swap: rate.js (one click listener per page load),
crates.js and poll.js (stop when their page is swapped away, except the sending page),
poll.js opens results in place. The job page now says how far an upload is instead of
"Upload not finished".

Tested on a throwaway copy of the app (own data, stub pipeline, every upload chunk
slowed to 4 s) in the built-in browser, during a 30 MB upload: Record -> Finds ->
Visits -> back -> Record (progress still moving), crate results with details opened
(still loaded), thumbs up (one toggle, saved), sort link, back/forward, visit page and
its Records chip, delete page and "Keep it", rename the visit on the sending page
(progress kept), End visit while sending (upload carries on, crate shows in Visits),
45s switch state kept, the job page redirecting to its results when done. Direct loads
of every page: 9 pages screenshotted at 390 px from main and from this branch on the
same data: identical, apart from cover thumbnails still loading and the "Turn on alerts"
button, which comes and goes between runs of main itself.

## 13. Shorter minimum segment for LPs: measured, not adopted

[video] min_segment_seconds 0.3 (now) vs 0.2, every LP key segmented and named again
with the local models only (no Claude), read rows on (scoreboard m34-seg03-*, m34-seg02-*):

| key | crops 0.3 -> 0.2 | right % 0.3 -> 0.2 | wrong % | duplicates % |
|---|---|---|---|---|
| IMG_5922 | 59 -> 71 | 86.0 -> 88.4 | 0.0 = | 0.0 -> 2.6 |
| IMG_5926 | 155 -> 167 | 78.4 -> 79.1 | 2.2 = | 0.9 = |
| 283205C9 | 75 -> 96 | 72.9 -> 74.6 | 0.0 = | 2.3 -> 2.2 |
| IMG_5954 | 49 -> 53 | 77.8 = | 2.2 = | 2.7 -> 5.3 |
| IMG_5955 | 77 -> 80 | 89.2 -> 90.8 | 1.5 = | 0.0 = |
| IMG_5960 | 90 -> 99 | 76.6 -> 75.3 | 7.8 = | 1.5 -> 3.0 |
| IMG_5961 | 70 -> 78 | 82.4 -> 80.4 | 5.9 = | 2.1 -> 4.2 |
| IMG_5962 | 70 -> 85 | 71.7 = | 8.7 = | 0.0 = |

Better on four keys, worse on two (a record cut in two names worse than whole), more
duplicates. The rule was "right up, wrong flat on all keys": not shipped. A better path
for the brief sightings (Sousa Forever!, 0.3 s) is probably a second look only at gaps
between segments, not a lower floor everywhere.

## 17. First 45s answer keys; read rows on for 45s

eval/truth/IMG_5966.csv (10 singles) and IMG_5967.csv (27) are drafted by me from the
video itself (frames every 0.25 s, read by eye), not from the pipeline's answers, then
looked up in data/discogs/catalog-kinds.db by catalog number on the label: each row has
the master and the release_id of the pressing whose catalog number matches. Rows to check
(confidence medium): the Capitol Latin Dance Set EP disc (Album 567, disc 2 not on
Discogs; master from the LP), Ralph Marterie's Mercury EP-1-3070, the two discs from RCA's
Listener's Digest box SPD-1 (Grieg, Beethoven; keyed to the box), and two Rocking Horse
children's singles (KO 14) that are not in the catalog. In IMG_5966 a Columbia company
sleeve at 14.5-17 s shows the picture sleeve under it through its hole: an empty sleeve,
not keyed. pmg: worth a look before these keys are used to tune 45s.

Re-scoring the live runs (scoreboard m35-45s-*):

| key | found % | right % | wrong % |
|---|---|---|---|
| IMG_5966 | 80.0 | 80.0 | 0.0 |
| IMG_5967 | 63.0 | 40.7 | 22.2 |
| IMG_5967 with read rows | 66.7 | 44.4 | 22.2 |

Read rows on 45s: one row added in IMG_5967 (The Three Little Pigs, a Rocking Horse
single not on Discogs), right; none in IMG_5966; wrong flat. Turned on
([singles.read_rows] enabled = true).

The six wrong in IMG_5967 are all the right song on the wrong Discogs entry, and the
label's catalog number would have told them apart: David Cassidy "Cherish" (named the
Bell 45,187 master, label says 45-150), Jackie Gleason (the 1953 single, label says EP
EBF-352), John Sebastian "You're A Big Boy Now" (label says The Lovin' Spoonful KA 225),
Grieg/Rubinstein (the Red Seal set; this disc is from the Listener's Digest box),
Goldilocks (another children's record), Judy Collins (a second Discogs master of the same
single; EKS-45709 is under 727249). Next for 45s: when the catalog number is read, prefer
the master holding that number over a title match.

## 18. 45s: a catalog number read with its side letter

Labels often print the side after the catalog number ("EKS-45709-A"); the exact lookup
then found nothing and the title search picked another Discogs entry. Now, when the number
as read finds nothing, it is looked up again without a trailing side letter
(catalog.by_catno; only 45s use it, [singles.vlm] catno_first, so LP keys cannot change).
Both 45s keys re-identified with local naming, current code vs this change
(scoreboard m36-*):

| key | right % | wrong % |
|---|---|---|
| IMG_5966 | 70.0 = | 0.0 = |
| IMG_5967 | 44.4 -> 48.1 | 22.2 -> 18.5 |

(Judy Collins "Amazing Grace" now names the EKS-45709 master.) Other misses from section 17
are misread numbers (Bell 45-159 for 45-150; the label's F3-352 instead of the album
number EBF-352) or a number not on Discogs; not attempted tonight.

## 19. 45s: prefer the entry holding the label's catalog number (measured, not shipped)

Branch m37-catno-entry ([singles.vlm] prefer_catno_entry): when the model picks the
song on another Discogs entry than the one the catalog number read off the label is on
(same artist, a side title in common), name the label's pressing instead. Measured with
local naming on the same segments and cached readings, main vs the branch:

| key | right % | wrong % |
|---|---|---|
| IMG_5966 | 70.0 = | 0.0 = |
| IMG_5967 | 48.1 = | 18.5 = |

It swapped 8 records across the five 45s stacks (5963-5967), each to the same record's
pressing with that number (Kay Starr 4542, Steve Lawrence 45-10,085, Streisand 1-11364,
Happenings BTP-527, Earl Grant, Seals & Crofts, Glen Campbell, Steve Lawrence "Pretty
Blue Eyes"); none newly wrong by eye. But the keys score both entries as right, and
wrong did not fall, so by the rule it is not shipped. Prices moved for some (The
Happenings $0.05 -> $0.50: the pressing's asking price instead of the master's lowest).
The remaining wrong in IMG_5967 come from misread numbers (Bell 45-159 for 45-150, F3-352
for EBF-352), the OCR path naming without reading the number (Lovin' Spoonful KA 225),
and records not on Discogs: a better number reading, not this preference, is what would
move them.

## 20. 45s: the catalog number read off the label alone (branch m38-label-catno, live)

The frame goes to the model shrunk to 1024 px, where a label's small print is a few
pixels high: "Bell 45-159" for 45-150, "F3-352" for EBF-352. Now (labelcrop.py) the label
circle is found in the full-resolution still (Hough circle), cut out, and turned 0/90/180/270
degrees; the model is asked for only the label name and catalog number on each turn. The
frame's own number and the four label reads vote, and the winning number is used only if
it is on that label in the catalog; otherwise the reading is left as it was. For a crop OCR
already named, a voted number that belongs to another record overrules the OCR name.
[singles.vlm] label_catno; 45s only, so LP keys cannot change. Cost: 4 more local model
calls per single (IMG_5967: 70 s identify).

Same segments and cached readings, main vs branch (scoreboard m38-*):

| key | right % | wrong % |
|---|---|---|
| IMG_5966 | 70.0 = | 0.0 = |
| IMG_5967 | 48.1 -> 51.9 | 18.5 -> 14.8 |
| IMG_5966 at 1080p | 70.0 = | 0.0 = |
| IMG_5967 at 1080p | 29.6 -> 40.7 | 25.9 -> 18.5 |

(1080p: both keyed videos downscaled to 1080x1920 and run from segmenting on.) Fixed:
David Cassidy "Cherish" (Bell 45-150), Lovin' Spoonful (KA 225 overrules OCR's John
Sebastian), Gary Lewis "Jill" pressing (Liberty 55985); at 1080p also Judy Collins and
Vic Dana. By eye on IMG_5963-5965 nothing newly wrong: 6 more singles named (Romper Room
C-104, Cricketone C-130, Picnic theme, Joe Bataan, Little Brown Jug), a duplicate
Jefferson Airplane row gone, others moved to the pressing with the label's number.
Still unread: numbers the catalog does not have for that label (ABC-11435, 615-0015),
and singles not on Discogs. Polar unwrapping of curved text was not tried: the four
turns already read the straight catalog-number line.

Live 01:34 (24ea430; jobs.db backed up to data/web/jobs.db.bak-20261213-013428, gates
403/302/200/403). All five 45s stacks were re-run in full through the app (their previous
results copied to data/web/runprev-bak-20261213-0134/ first). Live, as the app shows them
now: IMG_5966 80.0% right / 0.0% wrong (unchanged); IMG_5967 51.9% right / 14.8% wrong
(was 44.4 / 22.2 before tonight's two 45s changes). Claude spend for the re-runs: about
$0.002.
