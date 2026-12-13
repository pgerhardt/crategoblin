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
