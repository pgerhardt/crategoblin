# Money list (M9): feasibility spike, 2026-12-12

Question: can this box keep a "money list" (records worth $50+ that collectors want) with
a picture of each cover, and recognise one in a crate video from its look alone, before
any text is read?

Short answer: the list is feasible with a slow nightly drip of Discogs calls; matching by
look needs a learned image-embedding model. The no-download method tried here (ORB
keypoints) finds the right cover only 26-29% of the time at a usable error rate.
Nothing here is deployed.

## How big is the list?

The dumps have no prices and no want/have counts, so the list has to come from the API.

| what | count | source |
|---|---|---|
| masters in the catalog | 2,619,228 | catalog-kinds.db |
| masters with an LP | 844,748 | |
| LP masters, 1950-1985 (pmg's crates are almost all from these years) | 329,331 | |
| ... with a noted cutting engineer or audiophile label in those years | 109,659 | shiny.db |
| records priced in pmg's 22 crates so far | 1,050 | ranked.json |
| ... at $20 or more | 14 (1.3%) | |
| ... at $50 or more | 4 (0.4%) | 3 of them with 50+ wants |

Pricing one album takes about 3 Discogs calls (versions, then the stats of the most-owned
pressings; tonight's re-ranks show ~8 cached responses per record including want/have).
At the 1 call per second limit that is ~86,000 calls a day:

- all 329k LP masters from 1950-85: ~1M calls, ~12 days for a first pass, then a
  refresh cycle of the same length;
- starting with the 110k with a shiny signal and the genres that fetch money (jazz, soul,
  psych, blues, early rock'n'roll, private press): a first useful list within 4 days.

If 1-3% of those masters clear $50 with 50+ wants (thrift crates show 0.4%, but they are
selected against money), the list holds 3,000-10,000 albums, 2-3 notable pressings each.

## Covers: fetch cost and storage

At 1 image per second (i.discogs.com only, the rule the app's art step already keeps):
20,000-30,000 covers take 6-8 hours. Measured on data/art (437 covers fetched tonight):
76 KB per 600 px cover and 7 KB per thumbnail, so 30,000 covers are ~2.5 GB. An
embedding per cover (512 floats, half precision) is 1 KB: 30 MB for the whole list, small
enough to search by brute force on the GPU in milliseconds.

## Matching a crop to its cover: tiny test

eval/spike/money_list_orb.py. Index: the 435 catalog covers in data/art, which belong
to records in tonight's crates, so the right answer is known. Queries: 150 video crops of
records whose cover is in the index, plus 50 whose cover is not (to count false matches).
ORB features (1000 per image, 480 px), ratio test, RANSAC homography; score is the number
of inliers.

| rule | right cover found | wrong cover | false match (cover not in index) |
|---|---|---|---|
| best match, any score | 64/150 (43%) | 86 | - |
| 15+ inliers | 44/150 (29%) | 9 | 8/50 |
| 15+ inliers and twice the runner-up | 39/150 (26%) | 8 | 6/50 |
| 30+ inliers | 16/150 (11%) | 1 | 2/50 |

0.8 s per crop against 435 covers on the CPU; it grows with the index, so 30,000 covers
would also be too slow (~1 minute per crop). Crate crops are angled, partly hidden by the
next sleeve and often glared; keypoints on 1960s covers (big flat type, photos) match
poorly. Not good enough to flag a find.

## What would work

1. A learned image embedding (CLIP / SigLIP / DINOv2 class, 0.3-1 GB of weights, runs on
   one 3090 next to vLLM). Index the money-list covers once; per crop, embed (a few ms)
   and take the top 5 by cosine similarity.
2. Verify the top 5 with what the box already has: the local Qwen3-VL picks among them
   (the verify prompt naming uses today), and the OCR words must not contradict the pick.
3. Only a verified match is a money-list hit; it goes to the top of the list with a
   "Looks like ..." line, never straight to an alert until measured on the keys.

Needs pmg's OK: downloading an embedding model's weights (1), and a standing nightly
Discogs drip for the list (reads only, within the rate limit).

## Part 2: a learned embedding (2026-12-13)

pmg approved one image model. **DINOv2-base** (Meta, facebook/dinov2-base, Apache-2.0),
the onnx-community ONNX export: data/models/dinov2-base/onnx/model.onnx, 346 MB. It runs
with onnxruntime-gpu on GPU 0, beside vLLM on GPU 1. Script: eval/spike/money_list_embed.py
(`CG_ROOT=<checkout> python eval/spike/money_list_embed.py 150`, then `hybrid(20)`).

**Index**: the 463 covers in data/art plus **1,997 distractor covers**. The distractors are
random LP masters from 1950-85, fetched read-only through the app's Discogs client and art
step at 1 image per second (eval/spike/money_list_distractors.py, seed 7, in
data/money-spike/distractors). They took about 70 minutes: two calls per cover (master,
then image). At that rate a 30,000-cover list is about 17 hours of drip.

**Queries**: 150 video crops whose cover is in the index, plus 50 whose cover is not. The
second group counts false matches. "Right" means the same cover the app's name points
to, so it inherits the app's own naming errors.

**Storage and speed**:
- A cover is 81 KB with its thumbnail (162 MB for 2,000).
- An embedding is 768 floats: 1.5 KB at half precision, about 45 MB for 30,000 covers.
- Embedding takes 4.8 ms per cover to index and 3.5-6 ms per query.
- Brute-force search over 30,000 is under a millisecond on the GPU.

### Embedding alone (cosine similarity)

| query image | top-1 | top-5 | at sim >= 0.7: right / wrong / false |
|---|---|---|---|
| raw crop, centre 224 | 23/150 | 42/150 | 4 / 14 / 11 of 50 |
| raw crop, whole | 7/150 | 12/150 | 2 / 14 / 11 of 50 |
| app's straightened cover, whole | 38/150 | 59/150 | 7 / 17 / 12 of 50 |
| **app's straightened cover, centre 224** | **56/150 (37%)** | **65/150 (43%)** | 17 / 15 / 12 of 50 |

The straightened covers in run/covers/ help a lot (2.4x the raw crop at top-1). Even so,
no similarity threshold separates right from wrong. Recall also drops as the index grows:
the same query set scored 67/150 top-1 with only ~40 distractors.

### Hybrid: embedding shortlist, then ORB geometry

The embedding's top 20 are re-checked with ORB + RANSAC. The score is inlier count.

| rule | right | wrong | false match (cover not in index) |
|---|---|---|---|
| best of 20, any score | 56/150 | 94 | - |
| 15+ inliers | 39/150 (26%) | 4 | 5/50 (10%) |
| 20+ inliers | 31/150 (21%) | 4 | 2/50 (4%) |
| 30+ inliers | 14/150 (9%) | 1 | 1/50 (2%) |

98 ms per query, no matter how large the index. ORB alone (Part 1) took 0.8 s per crop
against 435 covers and grows with the list: about a minute per crop at 30,000. So the
hybrid makes cover matching affordable at money-list scale, with recall and wrong rate
about what ORB alone gave on a tiny index.

### Verdict

- **Not good enough to flag a money-list find on its own.** At the 15+ inlier rule it
  finds about one in four covers, and 1 in 10 crops whose cover is not on the list still
  match something. A money-list alert must almost never be false, so this would need the
  local VLM to verify the top 5 (43% ceiling) before anything is shown.
- **As a third naming vote for ordinary records: small help, not worth wiring yet.** At 15+
  inliers the cover agrees with the app's name 39 times and disagrees 4 times. It only has
  an opinion on about 30% of records, and those are mostly the clear, front-facing covers
  that OCR and the VLM already name. Where it could earn its keep is as a tie-break on
  "check" rows. That needs keyed measurement first.
- **What would move it**:
  - A stronger embedding: DINOv2-large or SigLIP, at 1-1.5 GB of weights. Each is a new
    download that needs pmg's OK.
  - Indexing several crops per cover (whole, top band, centre).
  - Using more than one video frame per record.

  The straightened cover was the biggest single gain, so crop quality matters more than
  the model.

No matching is deployed.

## Part 3: a larger model, DINOv2-large (2026-12-13)

pmg approved trying a bigger model. **DINOv2-large** (Meta, facebook/dinov2-large,
Apache-2.0), the onnx-community ONNX export: data/models/dinov2-large/onnx/model.onnx,
1.2 GB (sha256 prefix 305351060a1939d9). It runs on GPU 0 next to vLLM on GPU 1, and vLLM was
untouched. Script: the same eval/spike/money_list_embed.py, with
`CG_EMBED_MODEL=dinov2-large`. SigLIP was not tried: DINOv2-large answered the question.

data/art has grown since Part 2 (479 catalog covers now, 1,997 distractors), so I re-ran
the base model on today's index and query set. The two columns below compare the two
models on the same 150 + 50 queries.

| measure | DINOv2-base | DINOv2-large |
|---|---|---|
| straightened cover, centre: top-1 | 44/150 (29%) | 50/150 (33%) |
| straightened cover, centre: top-5 | 58/150 (39%) | **72/150 (48%)** |
| raw crop, centre: top-1 / top-5 | 26 / 33 | 39 / 60 |
| hybrid (top 20 + ORB), 15+ inliers: right / wrong / false | 35 / 5 / 8 of 50 | 36 / 4 / 7 of 50 |
| hybrid, 30+ inliers: right / wrong / false | 15 / 2 / 1 | 15 / 1 / 1 |
| index time per cover | 4.8 ms | 9.6 ms |
| query time (embedding) / with ORB check | 3.6 ms / 96 ms | 8.5 ms / 104 ms |
| GPU 0 memory while loaded | +0.8 GB | +2.3 GB |
| model on disk | 346 MB | 1.2 GB |
| one embedding (half precision) / 30,000 covers | 1.5 KB / 45 MB | 2 KB / 60 MB |

Of the "false" matches at 15+ inliers, 3 of 8 (base) and 3 of 7 (large) were the same
record under another cover key (the same album filed under a second Discogs entry). So the
real false-match rate is about 8-10% for both.

**What it means.**
- The larger model puts the right cover in the top 5 about half the time (48%, against
  39%). That is the number that matters if the local VLM is asked to pick among the top 5.
- With the ORB check on top, both models end up in the same place: about a quarter of
  covers found at 15+ inliers, with 4-5 wrong and about 8% false matches. The geometric
  check, not the embedding, is now the limit.
- Still not good enough to flag money-list finds by itself, and no better as a third
  naming vote than Part 2. No matching is deployed.
- If this is picked up again, the next step is the VLM picking among the top 5 from
  DINOv2-large (48% ceiling), not a bigger embedding model.
