# Box limits, measured (2026-12-14)

pmg: "This machine is a workhorse not an appliance. Do the best performance it can while
not crashing it." The limits below are the fastest settings measured that stay safe when
everything overlaps. Background: docs/incident-2026-12-13-oom.md.

## Hardware and standing load

- AMD Ryzen 9 5950X, 16 cores / 32 threads; 62 GiB RAM; 2x RTX 3090 (24 GiB each).
- vLLM (Qwen3-VL-8B) on GPU 1: 21.9 GiB of GPU 1, about 7 GiB of RAM.
- Cover-model training on GPU 0: 9 GiB of GPU 0, about 2 GiB of RAM, about 2 CPU cores.
  It is CPU-bound (GPU 0 mostly idle between batches).
- pmg's own desktop apps: budgeted at 16 GiB.

## Still decoding (the burst behind the incident)

The 166 stills requested at 21:53-21:57 on 2026-12-13, from 11 crates (4K SDR, 4K HDR and
720p HDR clips), through crategoblin.video.decode only, 40 request threads as in the web
app, into a scratch folder. Each level was aborted below 12 GiB available (none were).

| max_ffmpeg | threads each | still pick | GPU decode | training running | stills/s | peak ffmpeg | their peak RSS | min available | CPU busy (median) |
|---|---|---|---|---|---|---|---|---|---|
| 4 | 2 | full size | - | yes | 1.35 | 7* | 5.6 GiB | 33.0 GiB | 51% |
| 8 | 2 | full size | - | yes | 1.36 | 8 | 8.3 GiB | 29.1 GiB | 74% |
| 12 | 2 | full size | - | yes | 1.37 | 12 | 13.7 GiB | 25.1 GiB | 80% |
| 16 | 2 | full size | - | yes | 1.36 | 16 | 14.9 GiB | 23.3 GiB | 81% |
| 4 | 2 | 960 | - | yes | 1.40 | 4 | 2.8 GiB | 36.3 GiB | 37% |
| 8 | 2 | 960 | - | yes | 1.49 | 8 | 5.8 GiB | 34.2 GiB | 68% |
| 12 | 2 | 960 | - | yes | 1.47 | 12 | 8.0 GiB | 32.3 GiB | 87% |
| 16 | 2 | 960 | - | yes | 1.42 | 16 | 8.8 GiB | 31.1 GiB | 93% |
| 24 | 2 | 960 | - | yes | 1.44 | 24 | 12.1 GiB | 28.2 GiB | 98% |
| 4 | 2 | 960, small tone map | - | no | 1.91 | 7* | 2.0 GiB | 37.9 GiB | 33% |
| **8** | **2** | **960, small tone map** | - | no | **2.12** | 8 | 3.3 GiB | 37.4 GiB | 62% |
| 16 | 2 | 960, small tone map | - | no | 2.02 | 16 | 5.4 GiB | 35.9 GiB | 90% |
| 8 | 4 | 960, small tone map | - | no | 1.87 | 8 | 3.7 GiB | 37.0 GiB | 79% |
| 8 | auto | 960, small tone map | - | no | 1.21 | 8 | 7.5 GiB | 33.2 GiB | 85% |
| 16 | auto | 960, small tone map | - | no | 1.19 | 16 | 15.4 GiB | 26.8 GiB | 95% |
| 4 | 2 | 960, small tone map | NVDEC GPU 0 | no | 1.49 | 4 | 2.0 GiB | 38.2 GiB | 19% |
| 8 | 2 | 960, small tone map | NVDEC GPU 0 | no | 1.67 | 8 | 3.8 GiB | 36.9 GiB | 26% |
| 16 | 2 | 960, small tone map | NVDEC GPU 0 | no | 1.60 | 16 | 4.9 GiB | 35.6 GiB | 26% |

\* 7 at the start of two runs at max_ffmpeg 4: not reproduced by an instrumented rerun
(no sample over 4 in 60 stills); the sampler counts every process named ffmpeg on the box.
tests/test_limit.py shows the limiter itself never exceeds its count.

What the table says:
- More decoders past 8 do not help: the burst is bound by the work per still, and by the
  one web process that ranks the frames, not by the number of ffmpeg processes.
- The work per still was the lever. A 4K HDR still cost ~20 CPU-seconds: every frame of
  the 1 s window was tone-mapped in 32-bit float at 4K and piped to Python (~700 MB).
  Now the frames are ranked at 960 px (tone-mapped after scaling) and only the sharpest
  is decoded at full size: ~10 CPU-seconds, and 166 stills in 78 s instead of 120 s. On
  42 stills the result is the same frame in 29, near-identical in 34; sharpness of the
  kept still vs before: median 1.00, worst 0.82.
- 2 threads per ffmpeg beats 4 and "auto" (auto: 5-15 threads each, contention and double
  the memory).
- GPU decoding (NVDEC) cuts CPU use by more than half but is ~20% slower for these short
  windows (GPU context set-up per clip). Off by default (`[video] hwaccel`), a switch for
  when the CPU is the scarce resource. Never on GPU 1: vLLM leaves ~2.7 GiB there.

## Chosen numbers and why

| setting | was | now | why |
|---|---|---|---|
| [video] max_ffmpeg | 4 | 8 | fastest measured; 12-24 no faster and 2-4x the memory |
| [video] ffmpeg_threads | 2 | 2 | 4 and auto slower |
| [video] crop_workers | 4 | 8 | the pipeline's full-size frames share the same slots |
| [web] still_pick_width | (full) | 960 | half the CPU per still, same stills |
| [video] hwaccel | - | "" (off) | slower here; kept as a switch |
| [guard] min_available_gib | 8 | 8 | crash protection: decoders wait and guarded jobs stop below it |
| [guard] batch_memory_max_gib | 24 | 20 | 62 - pmg's apps 16 - vLLM 7 - web and a still burst 12 - floor 8 |

Worst realistic overlap at these numbers: pmg's apps 16 + vLLM 7 + web with a burst of 8
4K decoders (worst case full-size, ~1.2 GiB each) 11 + one pipeline job 4 + one training
run 5 (with loader workers, see below) = 43 GiB of 62, leaving 19 GiB above the floor.

## Who may run beside whom

- One shared decoder pool (box-wide lock files in $XDG_RUNTIME_DIR, the same for the web
  app, the pipeline, the cg CLI and scripts from any checkout or worktree).
- GPU 0: training and OCR; GPU 1: vLLM. `cg guard --resource gpu0|gpu1|cpu|net -- cmd`
  runs bulk jobs one at a time per resource, so two bulk jobs never share a resource
  while jobs on different resources may overlap.
- The web worker runs one video job at a time; [live] workers 3 and max_active_jobs 12
  are unchanged (live batches were measured on 2026-12-12; uploads wait in the queue).

## Training

The cover-model training read and distorted its images in the training loop, so GPU 0
sat idle between batches (it was CPU-bound at ~2 cores). With a DataLoader
(eval/cover_model/train.py --workers, branch cover-model), 60 batches of 96 pairs:

| loader workers | images/s | main process peak RSS |
|---|---|---|
| 0 (before) | 167 | 4.2 GiB |
| **6** | **461** | 5.6 GiB |
| 12 | 427 | 7.2 GiB |

6 is the default: 2.8x faster; 12 is no faster. Workers run cv2 and torch with one thread
each. An 8-epoch run drops from ~40 min to ~15 min. Run it as
`cg guard --resource gpu0 -- ...` so it never shares GPU 0 with another bulk job.

## Left conservative, and why

- The memory floor (8 GiB) and the batch ceiling (20 GiB) stay: they are what keeps a
  mistake from killing pmg's apps again, and they cost nothing while memory is plentiful.
- NVDEC is off: slower for these bursts; using GPU 1's decoder would risk vLLM's memory.
- The pipeline's analysis pass still tone-maps 4K HDR at full size before scaling. Doing
  it after scaling (as the still pick now does) would make 4K HDR crates several times
  faster, but changes the frames the segmenter sees: to be judged with `cg eval` first.
- The web app ranks frames in one process; past 8 decoders that process is the limit.
  Making the stills when a crate finishes (in the guarded job) would take them off the
  page view entirely: a follow-up.
