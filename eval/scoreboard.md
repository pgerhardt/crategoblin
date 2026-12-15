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
| 2026-12-11 20:45 | m2-ocr-vlm-large | 140 | 97.1 | 11.6 | 0.6 | 72.9 | 9.3 | Qwen3-VL-32B AWQ 4-bit (QuantTrio, vLLM, GPU1, 2 seqs, eager): same pipeline as vlm8b; 4.3 s/crop |
| 2026-12-11 20:49 | m2-ocr-vlm8b-IMG_5922 | 43 | 100.0 | 25.4 | 1.7 | 62.8 | 7.0 | untuned: IMG_5926 settings, Qwen3-VL-8B; IMG_5922 total 94s |
| 2026-12-11 20:51 | m2-ocr-vlm8b-283205C9 | 59 | 98.3 | 22.7 | 0.0 | 54.2 | 15.3 | untuned: IMG_5926 settings, Qwen3-VL-8B; 283205C9-C4E9-4468-8DDC-AF2A35B9F1DC total 140s |
| 2026-12-11 20:54 | m2-evalv2-IMG_5926 | 140 | 97.9 | 11.0 | 0.6 | 71.4 | 7.1 | re-score of the m2-ocr-vlm8b runs with stricter, punctuation/accent-insensitive artist+title matching |
| 2026-12-11 20:54 | m2-evalv2-IMG_5922 | 43 | 100.0 | 25.4 | 1.7 | 60.5 | 9.3 | re-score of the m2-ocr-vlm8b runs with stricter, punctuation/accent-insensitive artist+title matching |
| 2026-12-11 20:54 | m2-evalv2-283205C9 | 59 | 98.3 | 22.7 | 0.0 | 55.9 | 13.6 | re-score of the m2-ocr-vlm8b runs with stricter, punctuation/accent-insensitive artist+title matching |
| 2026-12-11 20:59 | m2-artistgate-IMG_5926 | 140 | 97.9 | 11.0 | 0.6 | 69.3 | 7.1 | VLM pick must match the artist read: token_set >= 85, or a shared name of 5+ letters, or artist/title swapped; compilations exempt |
| 2026-12-11 20:59 | m2-artistgate-IMG_5922 | 43 | 100.0 | 25.4 | 1.7 | 58.1 | 9.3 | VLM pick must match the artist read: token_set >= 85, or a shared name of 5+ letters, or artist/title swapped; compilations exempt |
| 2026-12-11 21:00 | m2-artistgate-283205C9 | 59 | 98.3 | 22.7 | 0.0 | 55.9 | 10.2 | VLM pick must match the artist read: token_set >= 85, or a shared name of 5+ letters, or artist/title swapped; compilations exempt |
| 2026-12-11 21:03 | m2-uprightprompt-IMG_5926 | 140 | 97.9 | 11.0 | 0.6 | 70.0 | 10.0 | prompts name the upright cover; ignore flipped-forward, behind, upside-down, signs |
| 2026-12-11 21:04 | m2-uprightprompt-IMG_5922 | 43 | 100.0 | 25.4 | 1.7 | 67.4 | 11.6 | prompts name the upright cover; ignore flipped-forward, behind, upside-down, signs |
| 2026-12-11 21:06 | m2-uprightprompt-283205C9 | 59 | 98.3 | 22.7 | 0.0 | 61.0 | 6.8 | prompts name the upright cover; ignore flipped-forward, behind, upside-down, signs |
| 2026-12-11 21:07 | m2-titlegate-IMG_5926 | 140 | 97.9 | 11.0 | 0.6 | 66.4 | 5.0 | upright prompts + strict title gate (numbers, editions, ratio 85 or whole title contained) |
| 2026-12-11 21:08 | m2-titlegate-IMG_5922 | 43 | 100.0 | 25.4 | 1.7 | 65.1 | 0.0 | upright prompts + strict title gate (numbers, editions, ratio 85 or whole title contained) |
| 2026-12-11 21:09 | m2-titlegate-283205C9 | 59 | 98.3 | 22.7 | 0.0 | 52.5 | 5.1 | upright prompts + strict title gate (numbers, editions, ratio 85 or whole title contained) |
| 2026-12-11 21:11 | m2-gatedcands-IMG_5926 | 140 | 97.9 | 11.0 | 0.6 | 68.6 | 5.0 | only candidates passing the title/artist checks are shown for verification |
| 2026-12-11 21:11 | m2-gatedcands-IMG_5922 | 43 | 100.0 | 25.4 | 1.7 | 65.1 | 2.3 | only candidates passing the title/artist checks are shown for verification |
| 2026-12-11 21:12 | m2-gatedcands-283205C9 | 59 | 98.3 | 22.7 | 0.0 | 55.9 | 6.8 | only candidates passing the title/artist checks are shown for verification |
| 2026-12-11 21:16 | m2-mergedups-IMG_5926 | 140 | 96.4 | 6.2 | 0.7 | 67.9 | 5.0 | fold neighbouring crops naming the same record (gap 3 s, unnamed between absorbed) |
| 2026-12-11 21:17 | m2-mergedups-IMG_5922 | 43 | 97.7 | 12.2 | 2.0 | 62.8 | 2.3 | fold neighbouring crops naming the same record (gap 3 s, unnamed between absorbed) |
| 2026-12-11 21:18 | m2-mergedups-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 55.9 | 5.1 | fold neighbouring crops naming the same record (gap 3 s, unnamed between absorbed) |
| 2026-12-11 21:22 | m2-mergedups-named-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 68.6 | 5.0 | fold only neighbouring crops that name the same record (gap 3 s), timed at the middle crop |
| 2026-12-11 21:23 | m2-mergedups-named-IMG_5922 | 43 | 100.0 | 10.2 | 2.0 | 65.1 | 2.3 | fold only neighbouring crops that name the same record (gap 3 s), timed at the middle crop |
| 2026-12-11 21:23 | m2-mergedups-named-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 54.2 | 6.8 | fold only neighbouring crops that name the same record (gap 3 s), timed at the middle crop |
| 2026-12-11 21:31 | m2-relsearch-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 70.7 | 7.1 | R4 step1: search all vinyl releases, release hits mapped to master; gates unchanged |
| 2026-12-11 21:33 | m2-relsearch-IMG_5922 | 43 | 100.0 | 12.0 | 2.0 | 65.1 | 2.3 | R4 step1: search all vinyl releases, release hits mapped to master; gates unchanged |
| 2026-12-11 21:35 | m2-relsearch-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 61.0 | 8.5 | R4 step1: search all vinyl releases, release hits mapped to master; gates unchanged |
| 2026-12-11 21:40 | m2-relsearch-gates-IMG_5926 | 140 | 97.9 | 8.0 | 0.7 | 67.9 | 6.4 | R4 step1b: + compilations need a Various read, no shared surname under different first names, name-only reads need a self-titled pick |
| 2026-12-11 21:41 | m2-relsearch-gates-IMG_5922 | 43 | 100.0 | 12.0 | 2.0 | 65.1 | 2.3 | R4 step1b: + compilations need a Various read, no shared surname under different first names, name-only reads need a self-titled pick |
| 2026-12-11 21:44 | m2-relsearch-gates-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 57.6 | 3.4 | R4 step1b: + compilations need a Various read, no shared surname under different first names, name-only reads need a self-titled pick |
| 2026-12-11 21:48 | m2-relsearch-gates2-IMG_5926 | 140 | 97.9 | 6.8 | 0.7 | 72.1 | 5.7 | R4 step1b: release search + compilations refused when a single performer's name was read; no shared surname under different first names |
| 2026-12-11 21:49 | m2-relsearch-gates2-IMG_5922 | 43 | 100.0 | 12.0 | 2.0 | 65.1 | 2.3 | R4 step1b: release search + compilations refused when a single performer's name was read; no shared surname under different first names |
| 2026-12-11 21:51 | m2-relsearch-gates2-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 61.0 | 6.8 | R4 step1b: release search + compilations refused when a single performer's name was read; no shared surname under different first names |
| 2026-12-11 21:58 | m2-relsearch-retitle-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 74.3 | 5.7 | R4 step1c: + pressings issued under another title keep that title (as their master); exact-string tie-break among token_set ties |
| 2026-12-11 21:59 | m2-relsearch-retitle-IMG_5922 | 43 | 100.0 | 8.3 | 2.1 | 79.1 | 2.3 | R4 step1c: + pressings issued under another title keep that title (as their master); exact-string tie-break among token_set ties |
| 2026-12-11 22:01 | m2-relsearch-retitle-283205C9 | 59 | 96.6 | 10.9 | 0.0 | 64.4 | 8.5 | R4 step1c: + pressings issued under another title keep that title (as their master); exact-string tie-break among token_set ties |
| 2026-12-11 22:02 | m2-keyfix2-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 75.7 | 4.3 | same predictions as m2-relsearch-retitle; keys: pmg's 5 rulings + master_id only where no near-duplicate master exists |
| 2026-12-11 22:02 | m2-keyfix2-IMG_5922 | 43 | 100.0 | 8.3 | 2.1 | 79.1 | 2.3 | same predictions as m2-relsearch-retitle; keys: pmg's 5 rulings + master_id only where no near-duplicate master exists |
| 2026-12-11 22:02 | m2-keyfix2-283205C9 | 59 | 96.6 | 10.9 | 0.0 | 66.1 | 6.8 | same predictions as m2-relsearch-retitle; keys: pmg's 5 rulings + master_id only where no near-duplicate master exists |
| 2026-12-11 22:09 | m2-upsidedown-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 75.7 | 4.3 | R4 step4: drop OCR lines the text classifier is >=0.95 sure read upside down (flipped-forward cover); keys as m2-keyfix2 |
| 2026-12-11 22:10 | m2-upsidedown-IMG_5922 | 43 | 100.0 | 8.3 | 2.1 | 79.1 | 2.3 | R4 step4: drop OCR lines the text classifier is >=0.95 sure read upside down (flipped-forward cover); keys as m2-keyfix2 |
| 2026-12-11 22:12 | m2-upsidedown-283205C9 | 59 | 96.6 | 10.9 | 0.0 | 66.1 | 8.5 | R4 step4: drop OCR lines the text classifier is >=0.95 sure read upside down (flipped-forward cover); keys as m2-keyfix2 |
| 2026-12-11 22:18 | m2-upsidedown-vlm-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 75.7 | 4.3 | R4 step4: + a VLM title found only in OCR's upside-down text is a flipped cover, not named |
| 2026-12-11 22:19 | m2-upsidedown-vlm-IMG_5922 | 43 | 100.0 | 8.3 | 2.1 | 76.7 | 2.3 | R4 step4: + a VLM title found only in OCR's upside-down text is a flipped cover, not named |
| 2026-12-11 22:21 | m2-upsidedown-vlm-283205C9 | 59 | 98.3 | 10.8 | 0.0 | 67.8 | 6.8 | R4 step4: + a VLM title found only in OCR's upside-down text is a flipped cover, not named |
| 2026-12-11 22:25 | m2-upsidedown-vlm2-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 75.7 | 4.3 | R4 step4: as m2-upsidedown-vlm, ignoring upside-down OCR lines under half the title's length |
| 2026-12-11 22:26 | m2-upsidedown-vlm2-IMG_5922 | 43 | 100.0 | 8.3 | 2.1 | 79.1 | 2.3 | R4 step4: as m2-upsidedown-vlm, ignoring upside-down OCR lines under half the title's length |
| 2026-12-11 22:28 | m2-upsidedown-vlm2-283205C9 | 59 | 98.3 | 10.8 | 0.0 | 66.1 | 6.8 | R4 step4: as m2-upsidedown-vlm, ignoring upside-down OCR lines under half the title's length |
| 2026-12-11 22:44 | m2-claude-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 85.0 | 5.0 | R4 part A: + Claude fallback on unnamed crops (Haiku 5.5, Sonnet 5.5 if unsure), gates as local; $0.0744 |
| 2026-12-11 22:44 | m2-claude-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 86.0 | 4.7 | R4 part A: + Claude fallback on unnamed crops (Haiku 5.5, Sonnet 5.5 if unsure), gates as local; $0.0129 |
| 2026-12-11 22:44 | m2-claude-283205C9 | 59 | 98.3 | 10.8 | 0.0 | 74.6 | 8.5 | R4 part A: + Claude fallback on unnamed crops (Haiku 5.5, Sonnet 5.5 if unsure), gates as local; $0.0424 |
| 2026-12-11 23:06 | m2-roman-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 75.7 | 4.3 | scorer reads Roman volume numbers as digits (Vol. I = Vol. 1); local pipeline, no rerun |
| 2026-12-11 23:06 | m2-roman-IMG_5922 | 43 | 100.0 | 8.3 | 2.1 | 81.4 | 0.0 | scorer reads Roman volume numbers as digits (Vol. I = Vol. 1); local pipeline, no rerun |
| 2026-12-11 23:06 | m2-roman-283205C9 | 59 | 98.3 | 10.8 | 0.0 | 66.1 | 6.8 | scorer reads Roman volume numbers as digits (Vol. I = Vol. 1); local pipeline, no rerun |
| 2026-12-11 23:06 | m2-roman-claude-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 85.0 | 5.0 | scorer reads Roman volume numbers as digits; with Claude fallback, no rerun |
| 2026-12-11 23:06 | m2-roman-claude-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 88.4 | 2.3 | scorer reads Roman volume numbers as digits; with Claude fallback, no rerun |
| 2026-12-11 23:06 | m2-roman-claude-283205C9 | 59 | 98.3 | 10.8 | 0.0 | 74.6 | 8.5 | scorer reads Roman volume numbers as digits; with Claude fallback, no rerun |
| 2026-12-11 23:27 | m4-web-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 85.0 | 3.6 | web app run (upload, segment, identify + Claude, rank), fresh run dir |
| 2026-12-11 23:27 | m4-web-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 86.0 | 2.3 | web app run (upload, segment, identify + Claude, rank), fresh run dir |
| 2026-12-11 23:27 | m4-web-283205C9 | 59 | 98.3 | 10.8 | 0.0 | 78.0 | 8.5 | web app run (upload, segment, identify + Claude, rank), fresh run dir |
| 2026-12-12 00:17 | m4-stable-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 84.3 | 5.0 | shared answer caches; same names every run |
| 2026-12-12 00:17 | m4-stable-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 88.4 | 2.3 | shared answer caches; same names every run |
| 2026-12-12 00:17 | m4-stable-283205C9 | 59 | 98.3 | 7.9 | 0.0 | 74.6 | 8.5 | shared answer caches; same names every run |
| 2026-12-12 01:37 | m4-speed-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 84.3 | 5.0 | speed branch + titles read with words skipped; shared caches |
| 2026-12-12 01:37 | m4-speed-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 88.4 | 2.3 | speed branch + titles read with words skipped; shared caches |
| 2026-12-12 01:37 | m4-speed-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 74.6 | 8.5 | speed branch + titles read with words skipped; shared caches |
| 2026-12-12 03:23 | m4-keyfix2-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 84.9 | 4.3 | keys with pmg's rulings (Rampal, Polaski, seascape excluded); latest m4-web names |
| 2026-12-12 03:23 | m4-keyfix2-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 90.7 | 0.0 | keys with pmg's rulings (Rampal, Polaski, seascape excluded); latest m4-web names |
| 2026-12-12 03:23 | m4-keyfix2-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 76.3 | 6.8 | keys with pmg's rulings (Rampal, Polaski, seascape excluded); latest m4-web names |
| 2026-12-12 07:55 | m7-names-IMG_5926 | 140 | 97.9 | 5.5 | 0.7 | 84.9 | 4.3 | artist gate ignores a shared first name; Love Is re-named |
| 2026-12-12 07:55 | m7-names-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 90.7 | 0.0 | artist gate ignores a shared first name; Love Is re-named |
| 2026-12-12 07:55 | m7-names-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 76.3 | 6.8 | artist gate ignores a shared first name; Love Is re-named |
| 2026-12-12 08:01 | m7-names-IMG_5926 | 140 | 97.9 | 5.5 | 0.7 | 84.9 | 4.3 | artist gate: a shared first name alone is no match (whole-name misreads still are) |
| 2026-12-12 08:01 | m7-names-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 90.7 | 0.0 | artist gate: a shared first name alone is no match (whole-name misreads still are) |
| 2026-12-12 08:01 | m7-names-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 76.3 | 6.8 | artist gate: a shared first name alone is no match (whole-name misreads still are) |
| 2026-12-12 08:08 | m7-names2-IMG_5926 | 140 | 97.9 | 5.5 | 0.7 | 84.9 | 4.3 | first-name artist gate + sticker song is no album title |
| 2026-12-12 08:08 | m7-names2-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 90.7 | 0.0 | first-name artist gate + sticker song is no album title |
| 2026-12-12 08:08 | m7-names2-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 76.3 | 5.1 | first-name artist gate + sticker song is no album title |
| 2026-12-12 08:34 | m7-keyfix3-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 84.9 | 3.6 | Love Is ruling (pmg); name-only OCR picks go to the vision model |
| 2026-12-12 08:34 | m7-keyfix3-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 90.7 | 0.0 | Love Is ruling (pmg); name-only OCR picks go to the vision model |
| 2026-12-12 08:34 | m7-keyfix3-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 76.3 | 5.1 | Love Is ruling (pmg); name-only OCR picks go to the vision model |
| 2026-12-12 12:13 | m8-base-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 84.9 | 3.6 | baseline: model sees frames at 768 px |
| 2026-12-12 12:14 | m8-base-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 90.7 | 0.0 | baseline: model sees frames at 768 px |
| 2026-12-12 12:14 | m8-base-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 76.3 | 5.1 | baseline: model sees frames at 768 px |
| 2026-12-12 12:14 | m8-base-IMG_5954 | 45 | 95.6 | 4.4 | 0.0 | 88.9 | 2.2 | baseline: model sees frames at 768 px |
| 2026-12-12 12:16 | m8-a1024-IMG_5926 | 140 | 97.9 | 4.2 | 0.7 | 86.3 | 3.6 | model sees frames at 1024 px |
| 2026-12-12 12:17 | m8-a1024-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 93.0 | 0.0 | model sees frames at 1024 px |
| 2026-12-12 12:18 | m8-a1024-283205C9 | 59 | 96.6 | 6.6 | 0.0 | 76.3 | 3.4 | model sees frames at 1024 px |
| 2026-12-12 12:19 | m8-a1024-IMG_5954 | 45 | 95.6 | 6.5 | 0.0 | 93.3 | 0.0 | model sees frames at 1024 px |
| 2026-12-12 12:20 | m8-a1280-IMG_5926 | 140 | 97.9 | 3.5 | 0.7 | 86.3 | 5.0 | model sees frames at 1280 px |
| 2026-12-12 12:20 | m8-a1280-IMG_5922 | 43 | 100.0 | 4.3 | 2.2 | 90.7 | 0.0 | model sees frames at 1280 px |
| 2026-12-12 12:21 | m8-a1280-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 72.9 | 3.4 | model sees frames at 1280 px |
| 2026-12-12 12:21 | m8-a1280-IMG_5954 | 45 | 95.6 | 6.5 | 0.0 | 91.1 | 0.0 | model sees frames at 1280 px |
| 2026-12-12 12:23 | m8-a1536-IMG_5926 | 140 | 97.9 | 3.5 | 0.7 | 86.3 | 5.0 | model sees frames at 1536 px |
| 2026-12-12 12:24 | m8-a1536-IMG_5922 | 43 | 100.0 | 4.3 | 2.2 | 90.7 | 0.0 | model sees frames at 1536 px |
| 2026-12-12 12:25 | m8-a1536-283205C9 | 59 | 96.6 | 8.1 | 0.0 | 72.9 | 3.4 | model sees frames at 1536 px |
| 2026-12-12 12:27 | m8-a1536-IMG_5954 | 45 | 95.6 | 4.4 | 0.0 | 91.1 | 2.2 | model sees frames at 1536 px |
| 2026-12-12 12:30 | m8-b-cut-IMG_5926 | 140 | 97.9 | 6.1 | 0.7 | 88.5 | 3.6 | cover cut out at full resolution (model corners), model at 1024 px; OCR on whole frame |
| 2026-12-12 12:31 | m8-b-cut-IMG_5922 | 43 | 100.0 | 6.4 | 2.1 | 90.7 | 4.7 | cover cut out at full resolution (model corners), model at 1024 px; OCR on whole frame |
| 2026-12-12 12:32 | m8-b-cut-283205C9 | 59 | 94.9 | 11.1 | 0.0 | 67.8 | 10.2 | cover cut out at full resolution (model corners), model at 1024 px; OCR on whole frame |
| 2026-12-12 12:33 | m8-b-cut-IMG_5954 | 45 | 95.6 | 6.5 | 0.0 | 91.1 | 2.2 | cover cut out at full resolution (model corners), model at 1024 px; OCR on whole frame |
| 2026-12-12 12:35 | m8-c-warp-IMG_5926 | 140 | 97.9 | 6.8 | 0.7 | 87.8 | 3.6 | cover straightened when tilted, else cut; OCR and model on the cover, model at 1024 px |
| 2026-12-12 12:36 | m8-c-warp-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 90.7 | 4.7 | cover straightened when tilted, else cut; OCR and model on the cover, model at 1024 px |
| 2026-12-12 12:37 | m8-c-warp-283205C9 | 59 | 94.9 | 11.1 | 0.0 | 67.8 | 3.4 | cover straightened when tilted, else cut; OCR and model on the cover, model at 1024 px |
| 2026-12-12 12:39 | m8-c-warp-IMG_5954 | 45 | 95.6 | 6.5 | 0.0 | 88.9 | 2.2 | cover straightened when tilted, else cut; OCR and model on the cover, model at 1024 px |
| 2026-12-12 15:09 | vinyl-before-IMG_5926 | 140 | 88.6 | 0.8 | 0.0 | 84.9 | 3.6 | m5-deploy 66ab61f, old catalog (any vinyl, CD fallbacks) |
| 2026-12-12 15:09 | vinyl-before-IMG_5922 | 43 | 93.0 | 0.0 | 0.0 | 93.0 | 0.0 | m5-deploy 66ab61f, old catalog (any vinyl, CD fallbacks) |
| 2026-12-12 15:09 | vinyl-before-283205C9 | 59 | 76.3 | 2.2 | 0.0 | 72.9 | 3.4 | m5-deploy 66ab61f, old catalog (any vinyl, CD fallbacks) |
| 2026-12-12 15:09 | vinyl-before-IMG_5954 | 45 | 86.7 | 2.5 | 0.0 | 86.7 | 0.0 | m5-deploy 66ab61f, old catalog (any vinyl, CD fallbacks) |
| 2026-12-12 15:09 | vinyl-before-IMG_5955 | 68 | 91.2 | 0.0 | 0.0 | 91.0 | 0.0 | m5-deploy 66ab61f, old catalog (any vinyl, CD fallbacks) |
| 2026-12-12 15:09 | vinyl-after-IMG_5926 | 140 | 85.7 | 0.8 | 0.0 | 84.9 | 1.4 | LP only: [formats] allowed=[LP], catalog with vinyl kinds |
| 2026-12-12 15:09 | vinyl-after-IMG_5922 | 43 | 97.7 | 0.0 | 0.0 | 95.3 | 2.3 | LP only: [formats] allowed=[LP], catalog with vinyl kinds |
| 2026-12-12 15:09 | vinyl-after-283205C9 | 59 | 76.3 | 2.2 | 0.0 | 74.6 | 1.7 | LP only: [formats] allowed=[LP], catalog with vinyl kinds |
| 2026-12-12 15:09 | vinyl-after-IMG_5954 | 45 | 84.4 | 2.6 | 0.0 | 84.4 | 0.0 | LP only: [formats] allowed=[LP], catalog with vinyl kinds |
| 2026-12-12 15:09 | vinyl-after-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 92.5 | 0.0 | LP only: [formats] allowed=[LP], catalog with vinyl kinds |
| 2026-12-12 15:31 | bigclaim-off-IMG_5926 | 140 | 85.7 | 0.8 | 0.0 | 84.9 | 1.4 | rule 5 off: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:32 | bigclaim-off-IMG_5922 | 43 | 97.7 | 0.0 | 0.0 | 95.3 | 2.3 | rule 5 off: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:32 | bigclaim-off-283205C9 | 59 | 76.3 | 2.2 | 0.0 | 74.6 | 1.7 | rule 5 off: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:32 | bigclaim-off-IMG_5954 | 45 | 84.4 | 2.6 | 0.0 | 84.4 | 0.0 | rule 5 off: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:33 | bigclaim-off-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 92.5 | 0.0 | rule 5 off: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:33 | bigclaim-off-IMG_5960 | 78 | 87.2 | 1.4 | 0.0 | 82.1 | 5.1 | rule 5 off: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:33 | bigclaim-off-IMG_5962 | 47 | 87.2 | 4.7 | 0.0 | 82.6 | 4.3 | rule 5 off: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:34 | bigclaim-on-IMG_5926 | 140 | 85.7 | 0.8 | 0.0 | 84.9 | 1.4 | rule 5 on: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:34 | bigclaim-on-IMG_5922 | 43 | 97.7 | 0.0 | 0.0 | 95.3 | 2.3 | rule 5 on: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:34 | bigclaim-on-283205C9 | 59 | 76.3 | 2.2 | 0.0 | 74.6 | 1.7 | rule 5 on: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:34 | bigclaim-on-IMG_5954 | 45 | 84.4 | 2.6 | 0.0 | 84.4 | 0.0 | rule 5 on: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:35 | bigclaim-on-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 92.5 | 0.0 | rule 5 on: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:35 | bigclaim-on-IMG_5960 | 78 | 87.2 | 1.4 | 0.0 | 82.1 | 5.1 | rule 5 on: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 15:35 | bigclaim-on-IMG_5962 | 47 | 87.2 | 4.7 | 0.0 | 82.6 | 4.3 | rule 5 on: a find needs a name word in the OCR text; same predictions |
| 2026-12-12 13:42 | m8-base-IMG_5955 | 68 | 98.5 | 5.6 | 1.4 | 94.0 | 0.0 | crate 2 as processed live (1024 px) |
| 2026-12-12 17:17 | pmg-rulings-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 92.3 | 0.0 | keys with pmg's 2026-12-12 rulings on the 30-row sheet; live results at 527d559 |
| 2026-12-12 17:17 | pmg-rulings-IMG_5960 | 78 | 87.2 | 1.4 | 0.0 | 81.8 | 5.2 | keys with pmg's 2026-12-12 rulings on the 30-row sheet; live results at 527d559 |
| 2026-12-12 17:17 | pmg-rulings-IMG_5961 | 53 | 90.6 | 4.0 | 0.0 | 88.2 | 3.9 | keys with pmg's 2026-12-12 rulings on the 30-row sheet; live results at 527d559 |
| 2026-12-12 17:17 | pmg-rulings-IMG_5962 | 47 | 87.2 | 4.7 | 0.0 | 82.6 | 4.3 | keys with pmg's 2026-12-12 rulings on the 30-row sheet; live results at 527d559 |
| 2026-12-12 21:33 | m25-mostwanted-IMG_5922 | 43 | 93.0 | 0.0 | 0.0 | 93.0 | 0.0 | m25 Most wanted + 45s side-title rule (off for LPs); ranked same vs main |
| 2026-12-12 21:34 | m25-mostwanted-IMG_5926 | 140 | 88.6 | 0.8 | 0.0 | 84.9 | 3.6 | m25 Most wanted + 45s side-title rule (off for LPs); ranked same vs main |
| 2026-12-12 21:34 | m25-mostwanted-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 76.3 | 2.2 | 0.0 | 72.9 | 3.4 | m25 Most wanted + 45s side-title rule (off for LPs); ranked same vs main |
| 2026-12-12 21:34 | m25-mostwanted-IMG_5954 | 45 | 84.4 | 2.6 | 0.0 | 84.4 | 0.0 | m25 Most wanted + 45s side-title rule (off for LPs); ranked same vs main |
| 2026-12-12 21:35 | m25-mostwanted-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 92.3 | 0.0 | m25 Most wanted + 45s side-title rule (off for LPs); ranked same vs main |
| 2026-12-12 21:35 | m25-mostwanted-IMG_5960 | 78 | 87.2 | 1.4 | 0.0 | 81.8 | 5.2 | m25 Most wanted + 45s side-title rule (off for LPs); ranked same vs main |
| 2026-12-12 21:35 | m25-mostwanted-IMG_5961 | 53 | 90.6 | 4.0 | 0.0 | 88.2 | 3.9 | m25 Most wanted + 45s side-title rule (off for LPs); ranked same vs main |
| 2026-12-12 21:35 | m25-mostwanted-IMG_5962 | 47 | 87.2 | 4.7 | 0.0 | 82.6 | 4.3 | m25 Most wanted + 45s side-title rule (off for LPs); ranked same vs main |
| 2026-12-12 22:35 | m30-readrows-IMG_5922 | 43 | 93.0 | 0.0 | 0.0 | 93.0 | 0.0 | read rows on the live (Claude) run's predictions; vs live ranked.json |
| 2026-12-12 22:35 | m30-readrows-IMG_5926 | 140 | 89.3 | 0.8 | 0.0 | 84.9 | 4.3 | read rows on the live (Claude) run's predictions; vs live ranked.json |
| 2026-12-12 22:35 | m30-readrows-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 83.1 | 2.0 | 0.0 | 79.7 | 3.4 | read rows on the live (Claude) run's predictions; vs live ranked.json |
| 2026-12-12 22:35 | m30-readrows-IMG_5954 | 45 | 84.4 | 2.6 | 0.0 | 84.4 | 0.0 | read rows on the live (Claude) run's predictions; vs live ranked.json |
| 2026-12-12 22:35 | m30-readrows-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 92.3 | 0.0 | read rows on the live (Claude) run's predictions; vs live ranked.json |
| 2026-12-12 22:35 | m30-readrows-IMG_5960 | 78 | 91.0 | 1.4 | 0.0 | 85.7 | 5.2 | read rows on the live (Claude) run's predictions; vs live ranked.json |
| 2026-12-12 22:35 | m30-readrows-IMG_5961 | 53 | 90.6 | 4.0 | 0.0 | 88.2 | 3.9 | read rows on the live (Claude) run's predictions; vs live ranked.json |
| 2026-12-12 22:35 | m30-readrows-IMG_5962 | 47 | 87.2 | 4.7 | 0.0 | 82.6 | 4.3 | read rows on the live (Claude) run's predictions; vs live ranked.json |
| 2026-12-12 22:42 | m30-rerank-IMG_5922 | 43 | 93.0 | 0.0 | 0.0 | 93.0 | 0.0 | cg rank on a copy of the live run (Claude preds): read rows + title lookup |
| 2026-12-12 22:42 | m30-rerank-IMG_5926 | 140 | 89.3 | 0.8 | 0.0 | 85.6 | 3.6 | cg rank on a copy of the live run (Claude preds): read rows + title lookup |
| 2026-12-12 22:42 | m30-rerank-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 83.1 | 2.0 | 0.0 | 79.7 | 3.4 | cg rank on a copy of the live run (Claude preds): read rows + title lookup |
| 2026-12-12 22:42 | m30-rerank-IMG_5954 | 45 | 84.4 | 2.6 | 0.0 | 84.4 | 0.0 | cg rank on a copy of the live run (Claude preds): read rows + title lookup |
| 2026-12-12 22:42 | m30-rerank-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 92.3 | 0.0 | cg rank on a copy of the live run (Claude preds): read rows + title lookup |
| 2026-12-12 22:42 | m30-rerank-IMG_5960 | 78 | 91.0 | 1.4 | 0.0 | 85.7 | 5.2 | cg rank on a copy of the live run (Claude preds): read rows + title lookup |
| 2026-12-12 22:42 | m30-rerank-IMG_5961 | 53 | 90.6 | 4.0 | 0.0 | 88.2 | 3.9 | cg rank on a copy of the live run (Claude preds): read rows + title lookup |
| 2026-12-12 22:42 | m30-rerank-IMG_5962 | 47 | 87.2 | 4.7 | 0.0 | 82.6 | 4.3 | cg rank on a copy of the live run (Claude preds): read rows + title lookup |
| 2026-12-12 23:02 | m32-flipped-IMG_5922 | 43 | 93.0 | 0.0 | 0.0 | 93.0 | 0.0 | cg rank on a copy of the live run: flipped covers (Claude's upright read) on top of m30 |
| 2026-12-12 23:02 | m32-flipped-IMG_5926 | 140 | 89.3 | 0.8 | 0.0 | 85.6 | 3.6 | cg rank on a copy of the live run: flipped covers (Claude's upright read) on top of m30 |
| 2026-12-12 23:02 | m32-flipped-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 84.7 | 2.0 | 0.0 | 81.4 | 3.4 | cg rank on a copy of the live run: flipped covers (Claude's upright read) on top of m30 |
| 2026-12-12 23:02 | m32-flipped-IMG_5954 | 45 | 84.4 | 2.6 | 0.0 | 84.4 | 0.0 | cg rank on a copy of the live run: flipped covers (Claude's upright read) on top of m30 |
| 2026-12-12 23:02 | m32-flipped-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 92.3 | 0.0 | cg rank on a copy of the live run: flipped covers (Claude's upright read) on top of m30 |
| 2026-12-12 23:02 | m32-flipped-IMG_5960 | 78 | 91.0 | 1.4 | 0.0 | 85.7 | 5.2 | cg rank on a copy of the live run: flipped covers (Claude's upright read) on top of m30 |
| 2026-12-12 23:02 | m32-flipped-IMG_5961 | 53 | 90.6 | 4.0 | 0.0 | 88.2 | 3.9 | cg rank on a copy of the live run: flipped covers (Claude's upright read) on top of m30 |
| 2026-12-12 23:02 | m32-flipped-IMG_5962 | 47 | 87.2 | 4.7 | 0.0 | 82.6 | 4.3 | cg rank on a copy of the live run: flipped covers (Claude's upright read) on top of m30 |
| 2026-12-12 22:36 | m34-seg03-IMG_5922 | 43 | 86.0 | 0.0 | 0.0 | 86.0 | 0.0 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:37 | m34-seg02-IMG_5922 | 43 | 88.4 | 2.6 | 0.0 | 88.4 | 0.0 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:39 | m34-seg03-IMG_5926 | 140 | 80.0 | 0.9 | 0.0 | 78.4 | 2.2 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:42 | m34-seg02-IMG_5926 | 140 | 80.7 | 0.9 | 0.0 | 79.1 | 2.2 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:43 | m34-seg03-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 72.9 | 2.3 | 0.0 | 72.9 | 0.0 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:45 | m34-seg02-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 74.6 | 2.2 | 0.0 | 74.6 | 0.0 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:48 | m34-seg03-IMG_5954 | 45 | 80.0 | 2.7 | 0.0 | 77.8 | 2.2 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:51 | m34-seg02-IMG_5954 | 45 | 80.0 | 5.3 | 0.0 | 77.8 | 2.2 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:53 | m34-seg03-IMG_5955 | 68 | 91.2 | 0.0 | 0.0 | 89.2 | 1.5 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:55 | m34-seg02-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 90.8 | 1.5 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 22:58 | m34-seg03-IMG_5960 | 78 | 84.6 | 1.5 | 0.0 | 76.6 | 7.8 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 23:01 | m34-seg02-IMG_5960 | 78 | 83.3 | 3.0 | 0.0 | 75.3 | 7.8 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 23:06 | m34-seg03-IMG_5961 | 53 | 86.8 | 2.1 | 0.0 | 82.4 | 5.9 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 23:10 | m34-seg02-IMG_5961 | 53 | 84.9 | 4.2 | 2.1 | 80.4 | 5.9 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 23:12 | m34-seg03-IMG_5962 | 47 | 80.9 | 0.0 | 0.0 | 71.7 | 8.7 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 23:14 | m34-seg02-IMG_5962 | 47 | 80.9 | 0.0 | 0.0 | 71.7 | 8.7 | segment min 0.3 vs 0.2, local naming, read rows (m30) |
| 2026-12-12 23:20 | m35-45s-ranked-IMG_5966 | 10 | 80.0 | 0.0 | 0.0 | 80.0 | 0.0 | first 45s keys; live run re-scored |
| 2026-12-12 23:20 | m35-45s-read-IMG_5966 | 10 | 80.0 | 0.0 | 0.0 | 80.0 | 0.0 | first 45s keys; live run re-scored |
| 2026-12-12 23:20 | m35-45s-ranked-IMG_5967 | 27 | 63.0 | 0.0 | 0.0 | 40.7 | 22.2 | first 45s keys; live run re-scored |
| 2026-12-12 23:20 | m35-45s-read-IMG_5967 | 27 | 66.7 | 0.0 | 0.0 | 44.4 | 22.2 | first 45s keys; live run re-scored |
| 2026-12-12 23:25 | m36-base-IMG_5966 | 10 | 70.0 | 0.0 | 0.0 | 70.0 | 0.0 | 45s re-identified, local naming; side = catalog number side letter dropped when nothing found |
| 2026-12-12 23:25 | m36-side-IMG_5966 | 10 | 70.0 | 0.0 | 0.0 | 70.0 | 0.0 | 45s re-identified, local naming; side = catalog number side letter dropped when nothing found |
| 2026-12-12 23:25 | m36-base-IMG_5967 | 27 | 66.7 | 0.0 | 0.0 | 44.4 | 22.2 | 45s re-identified, local naming; side = catalog number side letter dropped when nothing found |
| 2026-12-12 23:25 | m36-side-IMG_5967 | 27 | 66.7 | 0.0 | 0.0 | 48.1 | 18.5 | 45s re-identified, local naming; side = catalog number side letter dropped when nothing found |
| 2026-12-13 01:34 | m38-label-IMG_5966 | 10 | 70.0 | 0.0 | 0.0 | 70.0 | 0.0 | 45s, local naming; label = catalog number also read off the label cut out of the frame, voted, checked in the catalog |
| 2026-12-13 01:34 | m38-label-IMG_5967 | 27 | 66.7 | 0.0 | 0.0 | 51.9 | 14.8 | 45s, local naming; label = catalog number also read off the label cut out of the frame, voted, checked in the catalog |
| 2026-12-13 01:34 | m38-base-1080p-IMG_5966 | 10 | 70.0 | 0.0 | 0.0 | 70.0 | 0.0 | 45s, local naming; label = catalog number also read off the label cut out of the frame, voted, checked in the catalog |
| 2026-12-13 01:34 | m38-label-1080p-IMG_5966 | 10 | 70.0 | 0.0 | 0.0 | 70.0 | 0.0 | 45s, local naming; label = catalog number also read off the label cut out of the frame, voted, checked in the catalog |
| 2026-12-13 01:34 | m38-base-1080p-IMG_5967 | 27 | 55.6 | 0.0 | 0.0 | 29.6 | 25.9 | 45s, local naming; label = catalog number also read off the label cut out of the frame, voted, checked in the catalog |
| 2026-12-13 01:34 | m38-label-1080p-IMG_5967 | 27 | 59.3 | 0.0 | 0.0 | 40.7 | 18.5 | 45s, local naming; label = catalog number also read off the label cut out of the frame, voted, checked in the catalog |
| 2026-12-13 04:27 | m39-rotated-labels-IMG_5966-4k | 10 | 80.0 | 0.0 | 0.0 | 80.0 | 0.0 | 45s: no flipped-cover guard when catalog number + label find the pressing; exact hits only |
| 2026-12-13 04:27 | m39-rotated-labels-IMG_5967-4k | 27 | 77.8 | 0.0 | 0.0 | 70.4 | 7.4 | 45s: no flipped-cover guard when catalog number + label find the pressing; exact hits only |
| 2026-12-13 04:27 | m39-rotated-labels-IMG_5966-1080p | 10 | 70.0 | 0.0 | 0.0 | 70.0 | 0.0 | 45s: no flipped-cover guard when catalog number + label find the pressing; exact hits only |
| 2026-12-13 04:27 | m39-rotated-labels-IMG_5967-1080p | 27 | 70.4 | 0.0 | 0.0 | 59.3 | 11.1 | 45s: no flipped-cover guard when catalog number + label find the pressing; exact hits only |
| 2026-12-13 05:16 | m40-label-number-IMG_5966-4k | 10 | 90.0 | 0.0 | 0.0 | 90.0 | 0.0 | 45s: B-side read named by label number when artist fits; format mark before catalog no. dropped |
| 2026-12-13 05:16 | m40-label-number-IMG_5967-4k | 27 | 85.2 | 0.0 | 0.0 | 77.8 | 7.4 | 45s: B-side read named by label number when artist fits; format mark before catalog no. dropped |
| 2026-12-13 05:16 | m40-label-number-IMG_5966-1080p | 10 | 70.0 | 0.0 | 0.0 | 70.0 | 0.0 | 45s: B-side read named by label number when artist fits; format mark before catalog no. dropped |
| 2026-12-13 05:16 | m40-label-number-IMG_5967-1080p | 27 | 77.8 | 0.0 | 0.0 | 66.7 | 11.1 | 45s: B-side read named by label number when artist fits; format mark before catalog no. dropped |
| 2026-12-13 09:33 | live-api-IMG_5955 | 68 | 94.1 | 0.0 | 0.0 | 92.3 | 1.5 | live API: 77 segmenter stills at 1024 px, one per second, local naming only (no Claude) |
| 2026-12-13 09:53 | live-speed-base-w1-b6-IMG_5955 | 68 | 94.1 | 0.0 | 0.0 | 92.3 | 1.5 | live speed baseline: 1 worker, batches of 6 (median 38.6 s) |
| 2026-12-13 09:53 | live-speed-w2-b6-IMG_5955 | 68 | 95.6 | 0.0 | 0.0 | 93.8 | 1.5 | 2 workers, batches of 6 (median 11.1 s; before the earlier-sighting merge fix) |
| 2026-12-13 09:53 | live-speed-m-w2-b6-1-IMG_5955 | 68 | 94.1 | 0.0 | 0.0 | 92.3 | 1.5 | 2 workers, batches of 6, earlier sighting kept (median 10.9 s) |
| 2026-12-13 09:53 | live-speed-m-w3-b6-1-IMG_5955 | 68 | 95.6 | 0.0 | 0.0 | 92.3 | 3.1 | 3 workers, batches of 6, earlier sighting kept (median 7.8 s) - kept |
| 2026-12-13 09:56 | live-speed-m-w3-b6-2-IMG_5955 | 68 | 92.6 | 0.0 | 0.0 | 89.2 | 3.1 | 3 workers, batches of 6, repeat on new JPEG bytes (median 8.0 s; Mantovani read as Volume 1, Kaempfert misread) |
| 2026-12-13 09:56 | live-speed-m-w3-b6-q84-IMG_5955 | 68 | 95.6 | 0.0 | 0.0 | 93.8 | 1.5 | 3 workers on the baseline's exact JPEG bytes: same accuracy test (speed not comparable: model server cache) |
| 2026-12-13 11:17 | pmg-review-pdf-before-IMG_5964 | 78 | 79.5 | 5.9 | 2.9 | 65.0 | 7.5 | live visit crate; keys before pmg's review PDF |
| 2026-12-13 11:17 | pmg-review-pdf-before-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 80.0 | 0.0 | live visit crate; keys before pmg's review PDF |
| 2026-12-13 11:17 | pmg-review-pdf-before-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 74.1 | 7.4 | live visit crate; keys before pmg's review PDF |
| 2026-12-13 11:18 | pmg-review-pdf-IMG_5964 | 78 | 79.5 | 5.9 | 2.9 | 25.0 | 37.5 | live visit crate; keys with pmg's review PDF rulings |
| 2026-12-13 11:18 | pmg-review-pdf-IMG_5965 | 82 | 86.6 | 1.4 | 0.0 | 84.6 | 0.0 | live visit crate; keys with pmg's review PDF rulings |
| 2026-12-13 11:18 | pmg-review-pdf-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 80.0 | 0.0 | live visit crate; keys with pmg's review PDF rulings |
| 2026-12-13 11:18 | pmg-review-pdf-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 74.1 | 7.4 | live visit crate; keys with pmg's review PDF rulings |
| 2026-12-13 21:44 | cases-missed-value-v1 | 3 cases | - | - | - | - | - | cases: 3 of 3 pass; failing: none |
| 2026-12-14 14:38 | review-keys-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 96.6 | 5.0 | 0.0 | 78.0 | 1.7 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5922 | 43 | 100.0 | 2.2 | 2.2 | 93.0 | 0.0 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5926 | 140 | 97.9 | 4.2 | 0.7 | 86.3 | 3.6 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5954 | 45 | 95.6 | 6.5 | 0.0 | 91.1 | 0.0 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5955 | 68 | 98.5 | 5.6 | 1.4 | 95.4 | 0.0 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 83.1 | 5.2 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 90.2 | 3.9 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5962 | 47 | 100.0 | 14.5 | 0.0 | 82.6 | 4.3 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5964 | 78 | 79.5 | 5.9 | 2.9 | 25.0 | 37.5 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5965 | 82 | 86.6 | 1.4 | 0.0 | 84.6 | 0.0 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 80.0 | 0.0 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 74.1 | 7.4 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:38 | review-keys-IMG_5974 | 26 | 96.2 | 0.0 | 0.0 | 0.0 | 100.0 | live crate, keys with all of pmg's Review verdicts to 2026-12-14 (notes tier apart) |
| 2026-12-14 14:42 | series-sleeve-IMG_5926 | 140 | 97.9 | 4.2 | 0.7 | 86.3 | 2.2 | replay: a series title read alone names no disc ([vlm] series_titles) |
| 2026-12-14 14:42 | series-sleeve-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 83.1 | 3.9 | replay: a series title read alone names no disc ([vlm] series_titles) |
| 2026-12-14 16:20 | ocr-spelled-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 84.4 | 3.9 | replay: OCR text spells one album, vision pick unsupported -> OCR (3/0.8/0.0) |
| 2026-12-14 16:49 | singles-acc-IMG_5964 | 78 | 79.5 | 12.3 | 2.7 | 25.0 | 12.5 | 45s: B-side read narrowed by artist, EP with no artist, label narrows a common number, title settles a 1-char number vote (vision step only; base same readings: 5964 2/1, 5965 10/0, 5966 8/0, 5967 20/2) |
| 2026-12-14 16:49 | singles-acc-IMG_5965 | 82 | 86.6 | 0.0 | 0.0 | 84.6 | 0.0 | 45s: B-side read narrowed by artist, EP with no artist, label narrows a common number, title settles a 1-char number vote (vision step only; base same readings: 5964 2/1, 5965 10/0, 5966 8/0, 5967 20/2) |
| 2026-12-14 16:49 | singles-acc-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 90.0 | 0.0 | 45s: B-side read narrowed by artist, EP with no artist, label narrows a common number, title settles a 1-char number vote (vision step only; base same readings: 5964 2/1, 5965 10/0, 5966 8/0, 5967 20/2) |
| 2026-12-14 16:49 | singles-acc-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 81.5 | 7.4 | 45s: B-side read narrowed by artist, EP with no artist, label narrows a common number, title settles a 1-char number vote (vision step only; base same readings: 5964 2/1, 5965 10/0, 5966 8/0, 5967 20/2) |
| 2026-12-14 16:52 | scorer-aliases-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 84.4 | 3.9 | SCORER change, not pipeline: elided article joined + [eval.aliases]; same predictions were 64 right / 4 wrong (Handel cantata row now right); all other keys unchanged |
| 2026-12-14 17:19 | singles-vote-IMG_5964 | 78 | 79.5 | 12.3 | 2.7 | 25.0 | 12.5 | 45s: 2 more frames per sighting, read when the sharpest does not settle it; vote label + number (vision step only; base on the same readings: 44/3 over the four) |
| 2026-12-14 17:19 | singles-vote-IMG_5965 | 82 | 85.4 | 0.0 | 0.0 | 84.6 | 0.0 | 45s: 2 more frames per sighting, read when the sharpest does not settle it; vote label + number (vision step only; base on the same readings: 44/3 over the four) |
| 2026-12-14 17:19 | singles-vote-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 90.0 | 0.0 | 45s: 2 more frames per sighting, read when the sharpest does not settle it; vote label + number (vision step only; base on the same readings: 44/3 over the four) |
| 2026-12-14 17:19 | singles-vote-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 85.2 | 7.4 | 45s: 2 more frames per sighting, read when the sharpest does not settle it; vote label + number (vision step only; base on the same readings: 44/3 over the four) |
| 2026-12-14 19:03 | lp6-spelled-283205C9 | 59 | 96.6 | 5.0 | 0.0 | 83.1 | 1.7 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5922 | 43 | 100.0 | 4.3 | 2.2 | 95.3 | 2.3 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 86.3 | 1.4 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5954 | 45 | 95.6 | 6.5 | 0.0 | 93.3 | 0.0 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5955 | 68 | 98.5 | 5.6 | 1.4 | 96.9 | 0.0 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5958 | 66 | 86.4 | 0.0 | 0.0 | 0.0 | 0.0 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5959 | 50 | 96.0 | 0.0 | 0.0 | 0.0 | 0.0 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 87.0 | 1.3 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 90.2 | 3.9 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5962 | 47 | 100.0 | 14.5 | 0.0 | 82.6 | 4.3 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5964 | 78 | 79.5 | 5.9 | 2.9 | 25.0 | 37.5 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5965 | 82 | 84.1 | 1.4 | 0.0 | 92.3 | 0.0 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 90.0 | 0.0 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 85.2 | 7.4 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 19:03 | lp6-spelled-IMG_5974 | 26 | 96.2 | 0.0 | 0.0 | 0.0 | 100.0 | cover spells the record out: passes the gates when nothing else fits (main: see notes 2026-12-14) |
| 2026-12-14 20:15 | pin7-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 96.6 | 5.0 | 0.0 | 83.1 | 1.7 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5922 | 43 | 100.0 | 4.3 | 2.2 | 95.3 | 2.3 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 86.3 | 1.4 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5954 | 45 | 95.6 | 6.5 | 0.0 | 93.3 | 0.0 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5955 | 68 | 98.5 | 5.6 | 1.4 | 96.9 | 0.0 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5958 | 66 | 86.4 | 0.0 | 0.0 | 0.0 | 0.0 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5959 | 50 | 96.0 | 0.0 | 0.0 | 0.0 | 0.0 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 87.0 | 1.3 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 90.2 | 3.9 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5962 | 47 | 100.0 | 14.5 | 0.0 | 82.6 | 4.3 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5964 | 78 | 79.5 | 5.9 | 2.9 | 25.0 | 37.5 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5965 | 82 | 84.1 | 1.4 | 0.0 | 92.3 | 0.0 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 90.0 | 0.0 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 85.2 | 7.4 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:15 | pin7-IMG_5974 | 26 | 96.2 | 0.0 | 0.0 | 0.0 | 100.0 | printed catalog number outranks a text match of the same title |
| 2026-12-14 20:30 | own8-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 96.6 | 5.0 | 0.0 | 83.1 | 1.7 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5922 | 43 | 100.0 | 4.3 | 2.2 | 95.3 | 2.3 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 87.1 | 0.7 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5954 | 45 | 95.6 | 6.5 | 0.0 | 93.3 | 0.0 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5955 | 68 | 98.5 | 5.6 | 1.4 | 96.9 | 0.0 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5958 | 66 | 86.4 | 0.0 | 0.0 | 0.0 | 0.0 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5959 | 50 | 96.0 | 0.0 | 0.0 | 0.0 | 0.0 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 87.0 | 1.3 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 90.2 | 3.9 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5962 | 47 | 100.0 | 14.5 | 0.0 | 82.6 | 4.3 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5964 | 78 | 79.5 | 5.9 | 2.9 | 25.0 | 37.5 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5965 | 82 | 84.1 | 1.4 | 0.0 | 92.3 | 0.0 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 90.0 | 0.0 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 85.2 | 7.4 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-14 20:30 | own8-IMG_5974 | 26 | 96.2 | 0.0 | 0.0 | 0.0 | 100.0 | own title beats a title filed under another album; cut-off or ambiguous numbers not used |
| 2026-12-15 00:52 | night19-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 98.3 | 7.9 | 0.0 | 81.4 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 00:52 | night19-IMG_5922 | 43 | 100.0 | 8.3 | 2.1 | 93.0 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 00:54 | night19-IMG_5926 | 140 | 97.9 | 4.8 | 0.7 | 89.2 | 0.7 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 00:57 | night19-IMG_5954 | 45 | 95.6 | 4.4 | 0.0 | 88.9 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 00:58 | night19-IMG_5955 | 68 | 100.0 | 5.5 | 1.4 | 98.5 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 00:59 | night19-IMG_5958 | 66 | 86.4 | 0.0 | 0.0 | 0.0 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:03 | night19-IMG_5959 | 50 | 92.0 | 0.0 | 0.0 | 0.0 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:05 | night19-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 89.6 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:10 | night19-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 92.2 | 2.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:12 | night19-IMG_5962 | 47 | 100.0 | 14.5 | 0.0 | 87.0 | 2.2 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:16 | night19-IMG_5964 | 78 | 76.9 | 7.5 | 3.0 | 25.0 | 25.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:19 | night19-IMG_5965 | 82 | 84.1 | 1.4 | 0.0 | 100.0 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:19 | night19-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 90.0 | 0.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:21 | night19-IMG_5967 | 27 | 100.0 | 15.6 | 0.0 | 85.2 | 7.4 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:22 | night19-IMG_5974 | 26 | 96.2 | 0.0 | 0.0 | 0.0 | 100.0 | two records in view, best still, handwriting, name guards, 45s B-side lookup (live main, whole run) |
| 2026-12-15 01:55 | acts20-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 98.3 | 6.5 | 0.0 | 83.1 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5922 | 43 | 100.0 | 6.4 | 2.1 | 95.3 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5926 | 140 | 97.9 | 3.5 | 0.7 | 89.2 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5954 | 45 | 95.6 | 4.4 | 0.0 | 93.3 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5955 | 68 | 100.0 | 5.5 | 1.4 | 98.5 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5958 | 66 | 86.4 | 0.0 | 0.0 | 0.0 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5959 | 50 | 92.0 | 0.0 | 0.0 | 0.0 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 89.6 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 92.2 | 2.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5962 | 47 | 100.0 | 14.5 | 0.0 | 87.0 | 2.2 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5964 | 78 | 75.6 | 4.8 | 1.6 | 25.0 | 12.5 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5965 | 82 | 76.8 | 0.0 | 0.0 | 100.0 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5966 | 10 | 100.0 | 36.8 | 10.5 | 90.0 | 0.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5967 | 27 | 100.0 | 10.0 | 0.0 | 92.6 | 3.7 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 01:55 | acts20-IMG_5974 | 26 | 96.2 | 0.0 | 0.0 | 0.0 | 100.0 | title past a marker, spelled-out records, one LP filed twice is one row, box sets, unsure-answer guards (fresh stills) |
| 2026-12-15 02:21 | acts20-final-283205C9-C4E9-4468-8DDC-AF2A35B9F1DC | 59 | 98.3 | 4.9 | 0.0 | 83.1 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5922 | 43 | 100.0 | 6.4 | 2.1 | 95.3 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5926 | 140 | 97.9 | 3.5 | 0.7 | 89.2 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5954 | 45 | 95.6 | 4.4 | 0.0 | 93.3 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5955 | 68 | 100.0 | 4.2 | 1.4 | 98.5 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5958 | 66 | 84.8 | 0.0 | 0.0 | 0.0 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5959 | 50 | 92.0 | 0.0 | 0.0 | 0.0 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5960 | 78 | 98.7 | 2.5 | 1.2 | 89.6 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 92.2 | 2.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5962 | 47 | 100.0 | 13.0 | 0.0 | 87.0 | 2.2 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5964 | 78 | 75.6 | 3.2 | 1.6 | 25.0 | 12.5 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5965 | 82 | 75.6 | 0.0 | 0.0 | 100.0 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5966 | 10 | 100.0 | 33.3 | 11.1 | 90.0 | 0.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5967 | 27 | 100.0 | 3.6 | 0.0 | 92.6 | 3.7 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 02:21 | acts20-final-IMG_5974 | 26 | 96.2 | 0.0 | 0.0 | 0.0 | 100.0 | acts20 as shipped: plus the act's name when joining, unnamed views folded into their neighbour (fresh stills) |
| 2026-12-15 03:36 | acts21-283205C9- | 59 | 98.3 | 4.9 | 0.0 | 84.7 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5922 | 43 | 100.0 | 6.4 | 2.1 | 95.3 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5926 | 140 | 97.9 | 4.2 | 0.7 | 89.2 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5954 | 45 | 97.8 | 4.3 | 0.0 | 95.6 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5955 | 68 | 100.0 | 4.2 | 1.4 | 98.5 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5958 | 66 | 84.8 | 0.0 | 0.0 | 0.0 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5959 | 50 | 88.0 | 0.0 | 0.0 | 0.0 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5960 | 78 | 100.0 | 1.2 | 1.2 | 90.9 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 92.2 | 2.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5962 | 47 | 100.0 | 14.5 | 0.0 | 87.0 | 2.2 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5964 | 78 | 74.4 | 4.8 | 1.6 | 25.0 | 12.5 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5965 | 82 | 75.6 | 1.6 | 0.0 | 100.0 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5966 | 10 | 100.0 | 33.3 | 11.1 | 90.0 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5967 | 27 | 100.0 | 6.9 | 0.0 | 92.6 | 0.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 03:36 | acts21-IMG_5974 | 26 | 96.2 | 7.4 | 0.0 | 0.0 | 100.0 | third set of name fixes, look-alike and sliding sleeves cut apart (fresh stills) |
| 2026-12-15 04:52 | acts23-283205C9 | 59 | 98.3 | 3.3 | 0.0 | 84.7 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5922 | 43 | 100.0 | 6.4 | 2.1 | 95.3 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5926 | 140 | 97.9 | 4.2 | 0.7 | 89.2 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5954 | 45 | 97.8 | 4.3 | 0.0 | 95.6 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5955 | 68 | 100.0 | 4.2 | 1.4 | 98.5 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5958 | 66 | 84.8 | 0.0 | 0.0 | 0.0 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5959 | 50 | 88.0 | 0.0 | 0.0 | 0.0 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5960 | 78 | 100.0 | 1.2 | 1.2 | 90.9 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5961 | 53 | 100.0 | 15.9 | 0.0 | 92.2 | 2.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5962 | 47 | 100.0 | 14.5 | 0.0 | 87.0 | 2.2 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5964 | 78 | 67.9 | 3.6 | 1.8 | 50.0 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5965 | 82 | 74.4 | 0.0 | 0.0 | 100.0 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5966 | 10 | 100.0 | 20.0 | 13.3 | 90.0 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5967 | 27 | 100.0 | 3.6 | 0.0 | 92.6 | 0.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 04:52 | acts23-IMG_5974 | 26 | 96.2 | 7.4 | 0.0 | 0.0 | 100.0 | same print joins two views of a 45, label number in the paid step (fresh stills) |
| 2026-12-15 12:06 | label-number-picks-IMG_5964 | 76 | 69.7 | 3.6 | 1.8 | 66.7 | 0.0 | 45s: the number on the label picks among singles of one act and song |
