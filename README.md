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
