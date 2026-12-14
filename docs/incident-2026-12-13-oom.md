# Incident: the box ran out of memory, 2026-12-13 21:55 MST

## What happened

At 21:53-21:57 MST the web app was asked for about 200 record stills in four minutes
(/jobs/{id}/still/{crop}, records from 11 crates: the stills' file times). The Review
page and record sheets show a record's still, made on first request by decoding a
second of the crate video at full size. Requests are served by the app's thread pool
(40 threads), and nothing limited how many decoders ran: the kernel's OOM report at
21:55:48 lists **39 ffmpeg processes of ours, 0.2-2.4 GB each** (the 4K clips' full-size
frames, decoded and scaled with default threading), about 43 GiB of the 62 GiB.

## Impact on pmg's own apps

The kernel killed pyghidra-mcp (21:55:48), ChatGPT (21:56:17) and Chrome (21:56:22);
GNOME crashed and took Remote Desktop down. crategoblin-web, vLLM and cloudflared
survived. sysstat shows memory back to normal by 22:00 (43 GiB available).

The first full cover-model training run stopping at 23:41 was not this: memory was fine
then (45 GiB available at 23:40, no OOM lines); it stopped with the Claude session that
had started it, and was restarted detached the next morning.

## Cause

`video/decode.frames` started one ffmpeg per call with no box-wide limit and default
threads; the still, frame and first-frame endpoints call it per request; the thread pool
let 40 run at once. The pipeline's crop step ran 8 at once as well, and a script or a
second process had no way to see the web app's decoders.

## Fix (branch ffmpeg-limit)

- `video/limit.py`: every ffmpeg holds one of `[video] max_ffmpeg` slots (4 at first; 8
  after measuring, docs/box-limits.md), counted with lock files in $XDG_RUNTIME_DIR (flock, released by the kernel if a process
  dies), so the web app, the pipeline and every script share one limit. A decoder also
  waits while the box has under `[guard] min_available_gib = 8` available.
- ffmpeg runs with `-threads 2 -filter_threads 2` (`[video] ffmpeg_threads`), which
  also roughly halves each decoder's memory; `frame_at` ends its decoder as soon as it
  has its frame. `[video] crop_workers` 8 -> 4.
- `guard.py` / `cg guard -- <cmd>`: a batch job runs in a systemd user scope with
  MemoryMax = `[guard] batch_memory_max_gib = 24` (no sudo), is stopped by a watchdog
  when the box drops under 8 GiB available, and guarded jobs run one at a time. The web
  worker's pipeline stages run under the same scope and watchdog.
- Training and spike scripts read stills and scans from disk (cv2.imread); none starts a
  decoder per sample, and none uses a DataLoader (so no worker processes to cap).

## Proof

- tests/test_limit.py: 40 simultaneous `frame_at` calls through a fake ffmpeg never run
  more than the limit; the limit holds across 6 separate processes; a dead holder frees
  its slot; decoders wait under the memory floor; the watchdog stops a job when memory
  is low; guarded jobs run one at a time; the scope carries MemoryMax.
- Dry run of the path that caused it (still.make for N records at once on a 4K crate
  video, 6a15376bd1cb, into a scratch folder):

| | requests at once | peak ffmpeg | their peak memory |
|---|---|---|---|
| before (main be2af4c), kept small on purpose | 6 | 6 | 7.1 GiB (1.2 each: 40 would be ~47) |
| after | 40 | 4 | 3.4 GiB |

  40 stills took 31 s instead of all at once; each later view is served from disk.

## What we check before bulk jobs now

- Nothing of ours already running (the idle check), and MemAvailable well above 8 GiB.
- Bulk work goes through `cg guard --` (or the worker), one job at a time.
- Any new code that runs ffmpeg goes through `crategoblin.video.decode` (CLAUDE.md).
