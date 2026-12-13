# Cover model plan (build plan Milestones 9 and 11): plan only

Written 2026-12-13. Nothing in this plan has been downloaded, trained or deployed. The
last section lists every download it needs, so pmg can answer yes or no once.

## Goal

The goal is a cover-image embedding that finds the right record from a crate crop. It
has three uses:
- a money-list hit, verified before anything is shown;
- a tie-break on "check" rows;
- naming records whose text OCR cannot read.

It is judged on the same test as the money-list spike, Parts 2 and 3
(docs/money-list-spike.md), so the numbers compare directly with today's best.

**Today's best** (DINOv2-large, not fine-tuned):
- straightened cover, centre crop: top-1 33%, top-5 48%;
- with the ORB check on top, at 15+ inliers: 36 right, 4 wrong, and about 8% false
  matches on covers not in the index.

Neither model is good enough to flag a find. In Parts 2 and 3, the straightened cover
mattered more than model size. That points to training on crate-like pictures, not to a
bigger model.

## Data sources and sizes

| source | what | how many | size | how fetched |
|---|---|---|---|---|
| Cover Art Archive (CAA) | front cover scans of MusicBrainz release groups, at 500 px | up to 30,000, the LP masters 1950-85 that also make the money list and its neighbours | about 70-80 KB each, so about 2.4 GB | MusicBrainz lookup from Discogs master URL to release group (1 request/s), then the CAA front-500 image (1/s): about 17 hours for 30,000, run over two nights |
| Discogs images (already here) | catalog covers in data/art and the spike's distractors | 984 + 1,997 | 43 MB + 162 MB | already fetched at 1/s through the app; nothing new |
| our crops | video crops of records the app named surely | 1,632 crops, 857 straightened covers, 967 sure-named rows | small (already here) | none |
| pmg's verdicts | Review and thumbs | 13 correct, 6 wrong | | none |
| unknown covers (Milestone 11, live today) | pmg's saved misses, with a Discogs link when given | 0 so far | | none |

**Our crops as training pairs.** A sure-named row gives a positive pair: the crop and its
catalog cover. That is about 900 real pairs today, growing with every crate.

**Weak labels.** Sure-named rows are about 92% right by the keys (the latest cg eval), so
roughly 1 in 12 pairs is wrong. Pairs confirmed by pmg's verdicts or an unknown-cover link
count double. Rows marked wrong are dropped as positives and kept as hard negatives.

**Holding out the test.** The 150 + 50 test queries come from specific crates. Crops from
those crates' videos are never used for training: the split is by video, not by crop.

## Licence notes

These are not legal advice. They are the points pmg should know before saying yes.

- **DINOv2** (Meta): Apache-2.0, for both the code and the weights. A fine-tuned copy can
  be kept and used freely.
- **Cover Art Archive images.**
  - The images are the rights holders' artwork. CAA hosts them, but does not license them
    for reuse.
  - The MusicBrainz metadata is CC0.
  - Training a private model for personal use, and never redistributing the images or
    the model, is the conservative way to use them.
  - The images stay under data/ (never in git) and are not served by the app.
- **Discogs images.**
  - They come under the Discogs API Terms of Use. The app already uses them for display.
  - Before Discogs images are used as *training* data, pmg should read the API terms'
    clause on images.
  - Until then the plan trains on CAA scans plus our own crops, and uses Discogs images
    only as the search index, as today.
- **pmg's videos and crops**: pmg's own.
- **Unknown covers**: pmg's own photos. The export carries no identities.

## Synthetic distortions (store-like)

Each CAA scan is turned into crate-like views on the fly, with OpenCV and numpy, which
are already installed:

- **perspective**: a tilt of up to about 25 degrees, the way a record is flipped forward
  in a crate;
- **occlusion**: the next sleeve covering 10-50% from the top or one side, and a hand or
  thumb blob;
- **glare and shrink-wrap**: elliptical highlights and specular streaks;
- **colour**: store light casts (fluorescent green, warm tungsten), white balance and
  exposure shifts;
- **blur and compression**: motion blur, defocus, down-scale then up-scale, and iPhone-
  like HEVC/JPEG artefacts (JPEG quality 60-90);
- **wear**: ring wear, spine fade, price stickers and saw-cut corners. These are pasted
  patches, used lightly;
- **framing**: a random crop around the cover, including the neighbouring sleeves'
  edges.

Settings go in config.toml under `[cover_model]`. The augmentation code is tested
offline: it is deterministic with a fixed seed.

## Model choice

**DINOv2-base, fine-tuned.** It is the model already measured here, it is Apache-2.0, it
gives 768-dimension embeddings, and it runs at 3.6 ms per query today.

**Head.** A small projection head (768 to 256), trained with a symmetric InfoNCE
(contrastive) loss. Positives are a distorted view and its clean scan, or a real crop and
its catalog cover. Every other cover in the batch is a negative, with hard negatives from
other pressings of the same artist and label.

**What is trained.** The last 4 transformer blocks and the head; the rest stays frozen.
That keeps the general features and trains fast. The model is then exported back to ONNX,
so the app's existing onnxruntime path runs it unchanged.

**Why not MobileCLIP**, named in the build plan:
- its weights are another download under Apple's own model licence;
- its edge is phone speed, and this box has a 3090.

It remains the fallback if fine-tuned DINOv2-base disappoints.

**Why not fine-tune DINOv2-large.** Part 3 showed only a small gain over base before any
training, at 3 times the memory. If base clears the bar below, large is not needed.

## GPU time on the 3090s, beside vLLM

- **GPU 1** runs vLLM (Qwen3-VL-8B, about 21.9 GB of 24 GB) and is left alone.
- **GPU 0** has about 23 GB free. OCR and embeddings use about 1-2.5 GB of it while a
  crate is being named.
- **Training**: a ViT-B/14 at 224 px, batch 128, half precision, with 8 blocks frozen,
  needs about 10-14 GB.
- **Throughput**, expected (to be measured in the first epoch): about 400-600 images/s.
  - 30,000 covers × 2 views × 20 epochs = 1.2 million images, so about 35-50 minutes per
    run.
  - A sweep of about 6 runs is a few hours.
- **When it runs**: at night, as a background job on GPU 0 only. It pauses (a checkpoint
  at each epoch) whenever a crate is queued or running, using the same idle check as
  deploys, so pmg's uploads come first.
- **Indexing** 30,000 covers with the fine-tuned model takes about 3 minutes.

## How it would be judged

- **Test set.** The Part 2/3 money-list test, unchanged:
  - 150 video crops whose cover is in the index, and 50 whose cover is not;
  - an index of the data/art covers plus the 1,997 distractors;
  - query = the straightened cover, centre crop.
- **Logging.** Results go to eval/scoreboard.md with `--name`. Every model is compared
  with DINOv2-base and DINOv2-large, not fine-tuned, on the same day's index.
- **Measures:**
  - top-1 and top-5;
  - right, wrong and false at the best similarity threshold;
  - the hybrid (top 20 + ORB) at 15, 20 and 30 inliers;
  - query time;
  - GPU 0 memory.
- **Bar to wire it in** (proposed): at least one of these.
  - **Cover matcher**: top-5 of at least 70%, and a threshold with no more than 2% false
    matches that still finds at least 40%.
  - **Tie-break on check rows**: over the keyed crates (`cg eval`), the share of records
    named rises with wrong names no higher, measured as a third vote.
- **Checking the 92% labels.** The 50 most confident disagreements between the model and
  the app's name go on the Review page for pmg. That also finds the app's own naming
  mistakes.
- **If neither bar is met**, nothing is wired in, and the measurements go in docs/.

## Order of work, once the downloads are approved

1. Install PyTorch and fetch the DINOv2-base weights (see below). Check that both GPUs
   still serve: vLLM untouched, OCR on GPU 0.
2. Fetch CAA covers at 1 request/s, first for the masters in the test index. That lets a
   CAA-only model be tested early.
3. Write and test the distortion code offline (seeded, with unit tests). Build the
   training pairs from our crops, holding out the test videos.
4. Train the first run at night, then evaluate and log it. Tune, at no more than 6 runs.
5. If it meets the bar: export to ONNX, index, and wire it in behind a config switch,
   off by default. Measure on the keys, then switch it on. Unknown covers with a link
   join the index and the training set from then on.

## Downloads this needs (one yes or no)

| # | what | size | why |
|---|---|---|---|
| 1 | **PyTorch with CUDA** (the wheel for this box's CUDA 13 runtime) into the app's .venv. Some NVIDIA libraries are already installed with onnxruntime-gpu and may be reused | about 2.5-3 GB on disk | training needs it; ONNX can only run a model, not train it |
| 2 | **DINOv2-base PyTorch weights** (facebook/dinov2-base, safetensors, Apache-2.0) plus the small `transformers` and `safetensors` packages | about 350 MB + about 15 MB | the model to fine-tune. Only the ONNX export is here now |
| 3 | **Cover Art Archive front covers**, at 500 px, up to 30,000, with one MusicBrainz lookup per cover (both at 1 request/s, read-only) | about 2.4 GB, about 17 hours spread over two nights | clean scans to distort into training views |
| - | no new Discogs downloads for training (licence, see above); no other models | 0 | |

**Totals**: about 5.5-6 GB of disk, leaving about 87 GB free (the floor is 60 GB), and
no change to vLLM, drivers or Docker.

Training would add a few hours of GPU 0 time at night, paused whenever a crate runs.

## Prep done before any download (2026-12-13, branch cover-model)

- **eval/cover_model/distort.py**: the store-like views described above. It is seeded and
  tested offline.
- **eval/cover_model/pairs.py**: freezes the test and builds the training pairs.
  - The test is the spike's rule (seed 1, 150 queries in the index and 50 not), frozen to
    data/cover-model/test.json. The index is the 492 data/art covers present today plus
    the 1,997 distractors.
  - `CG_COVER_TEST` makes eval/spike/money_list_embed.py use the frozen test.
- **eval/cover_model/fetch_caa.py**: the Cover Art Archive fetcher. It is written but not
  run.
  - One request per second across MusicBrainz and CAA.
  - Resumable through state.jsonl.
  - Stops below 62 GB free.
  - Uses a generic User-Agent.

**The split by video leaves almost no real pairs today.** The frozen test's 200 queries
come from 20 of the 22 crate videos. Only 1 sure-named crop is outside them.
- So the first model trains on CAA scans with synthetic distortions alone.
- Crops from new crates join training as they come.
- I kept the same test rather than shrinking it, so the numbers stay comparable with
  Parts 2 and 3.

**Baseline on the frozen test** (straightened cover, centre crop, not fine-tuned):

| model | top-1 | top-5 | right at ≤ 2% false (1 of 50) |
|---|---|---|---|
| DINOv2-base | 55/150 (37%) | 65/150 (43%) | 1/150, with 10 wrong |
| DINOv2-large | 66/150 (44%) | 78/150 (52%) | 2/150, with 7 wrong |

The bar in this plan is a top-5 of at least 70% with no more than 2% false matches, so
these baselines are far from it on both counts.

## MusicBrainz data and the cover list (2026-12-13, after pmg's typed yes)

- Downloaded the MusicBrainz JSON dump's release-group.tar.xz (2026-12-12, 1.2 GB, SHA-256
  checked) to data/musicbrainz/20261212/. eval/cover_model/mb_map.py streams it and keeps
  only Discogs master links: 351,958 masters linked to one release group
  (data/cover-model/mb-masters.tsv; 2,017 linked from several groups are left out).
- Of the first 30,000 keys only 4,322 were reachable that way (most random masters have no
  MusicBrainz link). data/cover-model/keys2.txt keeps the 4,247 reachable ones that are not
  test records, and fills to 30,000 with random reachable vinyl masters of 1950-85 (seed 14).
- The test's own records (its 493 releases and their 434 masters,
  data/cover-model/exclude.txt) are left out of the list and of training, so the score
  is not helped by training on the answers. The 353 catalog-cover keys were exactly such
  records, so they are no longer fetched.
- The fetcher reads the map (`--map`) and asks MusicBrainz nothing; only the Cover Art
  Archive is asked, once a second, anonymously.
