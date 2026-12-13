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
