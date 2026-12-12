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

    cg index-discogs                     # build data/discogs/catalog.db from the Discogs dumps
    cg catalog-search "Herb Alpert SRO"  # candidate masters from the local catalog
    cg identify data/run                 # name crops with local OCR -> predictions_ocr.json

`cg eval --name` appends a line to `eval/scoreboard.md`.

## Discogs catalog

Milestone 2 names records against a local copy of the Discogs catalog, built from the CC0
monthly dumps at https://data.discogs.com/ so lookups don't hit the API rate limit. Put
`discogs_YYYYMMDD_masters.xml.gz` and `discogs_YYYYMMDD_releases.xml.gz` in `data/discogs/`
(git-ignored; about 11 GB) and run `cg index-discogs`. The newest dumps there are used. The
releases table keeps vinyl only (`[catalog] vinyl_formats` in config.toml).

`cg identify RUN --vlm` also asks a local vision model about the crops OCR left unnamed: it
reads the cover as JSON, the catalog is searched with that, and the model then picks one of
the top candidates or none. Point `[vlm] base_url` and `model` at any OpenAI-compatible server
on this machine, for example vLLM:

    CUDA_VISIBLE_DEVICES=1 vllm serve Qwen/Qwen3-VL-8B-Instruct --host 127.0.0.1 --port 8000 \
        --max-model-len 4096 --max-num-seqs 16 --gpu-memory-utilization 0.92 \
        --limit-mm-per-prompt '{"image":1}'

Model replies are cached by image and prompt in `data/vlm_answers/`, shared by all runs, so
the same video gets the same readings every time (`[vlm] answer_cache`).

`cg identify` needs the OCR extra: `pip install -e ".[dev,ocr]"`. OCR text is cached per crop
in `RUN_DIR/ocr_cache.json`, so re-runs only redo the catalog matching. Thresholds are under
`[identify]` in config.toml.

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

### Claude fallback

`cg identify RUN_DIR --vlm --claude` asks the Claude API about crops the local pipeline
leaves unnamed: Claude Haiku 5.5 first, Claude Sonnet 5.5 only when Haiku says it is unsure.
It needs `pip install -e '.[claude]'` and `ANTHROPIC_API_KEY` in `.env` (see `.env.example`).
Spend is metered from each response's token usage against `[budget] max_usd_per_video`, and
all runs together against `[claude] max_usd_total` (running total in `data/claude_spend.json`).
Answers are cached by image and prompt in `data/claude_answers.json`, shared by all runs, so
re-runs and re-uploads cost nothing and name the same records. Output:
`RUN_DIR/predictions_claude.json` and `RUN_DIR/claude_cost.json`.

## Prices and ranking

```
cg rank data/run                 # one short line per named record, best first
cg rank data/run --details       # plus want/have, copies for sale, price source, Discogs link
cg rank data/run --no-liquidity  # rank by price alone
```

Sample output for the three test videos is in `reports/`.

Reads the run's newest predictions file and looks each record up on the Discogs API
(read-only, token from `DISCOGS_TOKEN`, about one request a second, answers cached under
`data/discogs_api/`). Writes `ranked.json` next to the predictions.

- **Price** is the lowest asking price of the master's main pressing (Discogs' price
  suggestions need seller settings). It is an asking price, not a sale price: a rough floor.
  Shown in whole dollars.
- **One price per album.** Discogs often has several masters for one album (Fiedler's
  "Gaîté Parisienne" has four). A cover can't say which, so a master is priced at the
  median over all of them: same title (accents, punctuation, "excerpts" and composer names
  aside), same numbers and volumes, mostly the same artist; never for "Various" (`[album]`).
- **Two entries for one record** (named within 2 s, same title and artist): the surer
  match stays, then the one more crops named, then the priced one, then the lower id.
- **Tier** and **FLIP** come from `[tiers]` and `[flip]` in `config.toml`.
- **QUEST** marks records on your Discogs want list (`DISCOGS_USER`, or the token's own
  account). Quest records rank first.
- **check these**: records the pipeline is unsure it named right (`[confidence]`: no title or
  artist read, self-titled picks from cover text alone, weak text matches) are listed after
  the ranking instead of by price. `--no-guard` ranks them all by price.
- **Price trust** (`--details` only): low when the priced pressing is owned by fewer than 20
  collectors and has 2 or fewer copies listed, a single ambitious asking price. A low-trust
  price earns no FLIP.
- **Sells fast / sells slow** is a placeholder from community wants per copy for sale. It
  nudges the ranking by up to ±35%; tune or switch it off under `[liquidity]`.

## Web app (first slice)

```
pip install -e ".[web]"
cg serve            # http://127.0.0.1:8790 (host and port under [web] in config.toml)
```

Pick a video on the phone; it uploads in 10 MB chunks over the tus protocol and resumes
if the connection drops (pick the same file again). One video runs at a time through
`cg segment`, `cg identify --vlm --claude` and `cg rank`; jobs and results live under
`data/web/` and survive a restart. The results list shows one row per record; tap a row
for details. Unsure matches sit folded under "check these". No login yet: keep it on
127.0.0.1 until the tunnel and access control from milestone 5 are in place.
Screenshots at phone width: `reports/screens/`.
