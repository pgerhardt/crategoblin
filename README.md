# crategoblin test videos

Crate-flip videos used as benchmarks. This branch shares no history with `main`, so normal
clones stay small. GitHub rejects files over 100 MB, so each video is stored in 45 MB parts
with a SHA-256 of the whole file.

Layout: `videos/<NAME>/<FILE>.partNN` and `videos/<NAME>/<FILE>.sha256`.

To get the videos into a working copy of `main`, run `scripts/fetch-test-videos.sh` there; it
assembles them into `data/videos/` and checks the checksums.

To add a video: `split -b 45M -d FILE videos/NAME/FILE.part`, write the checksum with
`sha256sum FILE | cut -d' ' -f1 > videos/NAME/FILE.sha256`, commit and push this branch.
Answer keys live on `main` under `eval/truth/`.

## Local-only videos

4K clips are too big to keep here (about half a gigabyte each), so for those this branch
holds only `videos/<NAME>/<FILE>.sha256`, with no parts. The video itself stays on the box at
`data/videos/<FILE>` (the web app also keeps its stored copy). `scripts/fetch-test-videos.sh`
reports such a clip as local-only and skips it; the eval finds it by that path, with its
answer key in `eval/truth/<NAME>.csv` as usual.

Local-only: `IMG_5954.MOV` (4K 60 fps HDR, 53 s, 538 MB).
