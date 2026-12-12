# Scoreboard

One line per scored run. Targets: found >= 90, duplicates <= 20, not a record <= 10, right >= 80, wrong <= 5.

| When | Run | Records | Found % | Duplicate % | Not a record % | Right % | Wrong % | Note |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-11 21:11 | m0-empty | 140 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | empty pipeline baseline |
| 2026-12-11 21:15 | m1-first-pass | 140 | 95.7 | 12.9 | 0.6 | 0.0 | 0.0 | color-signature runs, still=12 merge=14; thresholds tuned on this video |
| 2026-12-11 21:17 | m1-first-pass | 140 | 95.7 | 12.9 | 0.6 | 0.0 | 0.0 | color-signature runs, still=12 merge=14; thresholds tuned on this one video |
| 2026-12-11 19:55 | m2-ocr-only | 140 | 95.0 | 13.5 | 0.6 | 21.4 | 4.3 | RapidOCR (CPU) + local Discogs FTS, ocr_score re-rank, min_score 70 margin 5 tuned on this video |
| 2026-12-11 19:57 | m2-ocr-only | 140 | 95.0 | 13.5 | 0.6 | 24.3 | 4.3 | v2: near-duplicate titles are not rivals; min_score 75 margin 10, tuned on this video |
| 2026-12-11 20:09 | m2-ocr-v2 | 140 | 97.9 | 11.0 | 0.6 | 32.9 | 4.3 | mid-segment frame (trim 0.2); drop text in >6 crops over >10 s; cover band only; split run-together words; 75/10 |
| 2026-12-11 20:30 | m2-ocr-vlm8b | 140 | 97.9 | 11.0 | 0.6 | 70.7 | 7.9 | Qwen3-VL-8B (vLLM, GPU1): read JSON -> catalog -> pick 1 of 5; title gate 70; VLM overrules OCR on title disagreement |
