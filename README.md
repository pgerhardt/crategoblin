# crategoblin

Upload a phone video of flipping through a record crate; get back the records ranked by resale
value, with rarity tiers, Flip badges (worth buying to resell) and Quest badges (on your Discogs
want list).

Build plan: https://claude.ai/artifact/196Hy7vqXb9dT6rqnyfher

## Status

Milestone 0 (answer key and scoreboard) is in place. The pipeline itself starts in milestone 1.

## Setup

Needs Python 3.12+ and ffmpeg (built with zscale, for HDR iPhone video).

    pip install -e ".[dev]"
    pytest -q

## Commands

    cg label VIDEO --out data/sheets     # timestamped contact sheets for building an answer key
    cg eval                              # score an empty run against eval/truth/IMG_5926.csv
    cg eval --predictions out.json --name my-run --note "what changed"

`cg eval --name` appends a line to `eval/scoreboard.md`.

## Test videos

Benchmark videos live on the `test-videos` branch, split into parts. Fetch them with:

    scripts/fetch-test-videos.sh        # writes data/videos/

Each video has an answer key in `eval/truth/` with the same base name.

## Answer key

`eval/truth/IMG_5926.csv` has one row per sighting of a record in the demo video: when it is on
screen, artist, title, and (from milestone 2) its Discogs master ID. `confidence` is `low` where
the cover could not be fully read from the video. A record shown twice has two rows.

## Predictions format

    [{"t": 12.3, "artist": "...", "title": "...", "master_id": "12345"}, ...]

`t` is the time of the chosen frame. Leave out artist, title and master_id for a crop that was
found but not named.

## Secrets

Copy `.env.example` to `.env` on the machine that runs crategoblin. Never commit `.env`.
Videos, crops and the Discogs dump live in `data/`, which git ignores.

Discogs data is used under the Discogs API Terms of Use. This project is not affiliated with or
endorsed by Discogs.
