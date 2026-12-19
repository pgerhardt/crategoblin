"""cg: crategoblin command line."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

from crategoblin import config, evalscore

ROOT = Path(__file__).resolve().parents[2]


def cmd_label(args: argparse.Namespace) -> int:
    from crategoblin import label

    sheets = label.contact_sheets(Path(args.video), Path(args.out), fps=args.fps)
    print(f"wrote {len(sheets)} contact sheets to {args.out}")
    return 0


def cmd_segment(args: argparse.Namespace) -> int:
    import cv2
    import numpy as np
    from PIL import Image

    from crategoblin.video import decode, segment

    cfg = config.load()["video"]
    video, out = Path(args.video), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    def cut(ts, sigs, sharp, differ=None, slid=None):
        return segment.segments(ts, sigs, sharp, cfg["still_threshold"], cfg["merge_threshold"],
                                cfg["min_segment_seconds"], cfg.get("best_frame_trim", 0.0),
                                cfg.get("glimpse_seconds", 0.0), differ,
                                cfg.get("merge_detail_above", 0.0), slid)

    def apart(least):
        """Two looks taken for one cover: are they two, sharing less detail than `least`?"""
        def ask(a, b):
            shared = segment.detail_shared(*(
                cv2.imdecode(bands[int(np.abs(ts - t).argmin())], cv2.IMREAD_GRAYSCALE)
                for t in (a, b)))
            if shared < least:
                print(f"two covers at {a:.1f}s and {b:.1f}s ({shared:.2f} shared)", flush=True)
            return shared < least
        return ask if least else None

    def progress(ts, sigs, sharp):
        print(f"segments so far: {sum(not s.glimpse for s in cut(ts, sigs, sharp))}", flush=True)

    bands: list = []
    ts, sigs, sharp = segment.analyse(
        decode.frames(video, fps=cfg["analysis_fps"], width=cfg["analysis_width"],
                      scale_first=bool(cfg.get("tonemap_after_scale", False))),
        every=int(cfg["analysis_fps"] * 5), progress=progress, bands=bands)
    segs = cut(ts, sigs, sharp, apart(cfg.get("merge_min_detail", 0)),
               apart(cfg.get("slide_min_detail", 0)))
    preds, more = [], []
    n_alt, gap = int(cfg.get("alt_frames", 0)), float(cfg.get("alt_gap_seconds", 0.3))
    for i, s in enumerate(segs):
        entry = {"t": round(s.t_best, 2), "t_start": round(s.t_start, 2),
                 "t_end": round(s.t_end, 2), "sharpness": round(s.sharpness, 1)}
        if s.glimpse:
            entry["glimpse"] = True
        if not args.no_crops:
            entry["crop"] = f"crop_{i:04d}_{s.t_best:06.1f}s.jpg"
            # [video] alt_frames: the sighting's next sharpest frames, apart from the best
            # and each other (45s: a thumb or glare can hide the label in one frame)
            picked = [s.t_best]
            for t, sh in sorted(((t, sh) for t, sh in zip(ts, sharp)
                                 if s.t_start <= t <= s.t_end), key=lambda x: -x[1]):
                if len(picked) > n_alt:
                    break
                if all(abs(t - p) >= gap for p in picked):
                    picked.append(t)
            entry["alts"] = [f"alt_{i:04d}_{t:06.1f}s.jpg" for t in picked[1:]]
            more += list(zip(entry["alts"], picked[1:]))
            if not entry["alts"]:
                del entry["alts"]
        preds.append(entry)
    loose, mcfg = [], config.load().get("moving", {})
    if mcfg.get("enabled") and not args.no_crops:  # covers that never hold still (moving.py)
        loose = [{"t": round(t, 2), "sharpness": round(sh, 1), "crop": f"moving_{t:06.1f}s.jpg"}
                 for t, sh in segment.moving(ts, sharp, segs, mcfg.get("min_gap_seconds", 0.35),
                                             mcfg.get("per_gap", 5), mcfg.get("apart_seconds", 0.25),
                                             mcfg.get("min_sharpness", 0.5))]
        more += [(m["crop"], m["t"]) for m in loose]
    if not args.no_crops:  # one full-size frame per record, several decoded at once
        from concurrent.futures import ThreadPoolExecutor

        def save(job):
            e, t_best = job
            Image.fromarray(decode.frame_at(video, t_best)).save(out / e["crop"], quality=92)

        def save_alt(job):
            name, t = job
            Image.fromarray(decode.frame_at(video, t)).save(out / name, quality=92)

        with ThreadPoolExecutor(cfg.get("crop_workers", 8)) as ex:
            list(ex.map(save, zip(preds, (s.t_best for s in segs))))
            list(ex.map(save_alt, more))
    (out / "predictions.json").write_text(json.dumps(preds, indent=1))
    if loose or (out / "moving.json").exists():
        (out / "moving.json").write_text(json.dumps(loose, indent=1))
    print(f"{len(segs)} segments -> {out / 'predictions.json'}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    cfg = config.load()["eval"]
    truth = evalscore.load_truth(Path(args.truth))
    preds = evalscore.load_predictions(Path(args.predictions)) if args.predictions else []
    s = evalscore.score(truth, preds, cfg["time_slack_seconds"], cfg["fuzzy_match_threshold"])
    print(json.dumps(s.summary(), indent=2))
    # the "notes" tier (eval/truth-notes): identifications from forwarded notes, a tier
    # below pmg's own rulings: reported apart, never in the headline or the scoreboard
    side = ROOT / "eval" / "truth-notes" / Path(args.truth).name
    if preds and side.exists():
        n = evalscore.score(evalscore.load_truth(side), preds, cfg["time_slack_seconds"],
                            cfg["fuzzy_match_threshold"])
        print(json.dumps({"notes_tier": {k: v for k, v in n.summary().items()
                                         if k in ("truth_records", "right", "wrong")}}))
    if args.name:
        board = Path(args.scoreboard)
        if not board.exists():
            board.write_text(evalscore.SCOREBOARD_HEADER)
        when = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
        with open(board, "a") as f:
            f.write(evalscore.scoreboard_line(args.name, s, when, args.note) + "\n")
        print(f"logged to {board}")
    return 0


def cmd_index_discogs(args: argparse.Namespace) -> int:
    from crategoblin.identify import catalog

    cfg = config.load()["catalog"]
    dump_dir = ROOT / cfg["dump_dir"]
    masters = Path(args.masters) if args.masters else catalog.latest_dump(dump_dir, "masters")
    releases = None
    if not args.no_releases:
        releases = (Path(args.releases) if args.releases
                    else catalog.latest_dump(dump_dir, "releases"))
    if not masters and not releases:
        print(f"no dumps found in {dump_dir}")
        return 1
    print(f"masters: {masters}\nreleases: {releases}", flush=True)
    counts = catalog.build(Path(args.db or ROOT / cfg["db_path"]), masters, releases,
                           cfg["vinyl_formats"], cfg["batch_size"], cfg["progress_every"])
    print(json.dumps(counts))
    return 0


def cmd_catalog_search(args: argparse.Namespace) -> int:
    from crategoblin.identify import catalog

    cfg = config.load()["catalog"]
    con = catalog.connect(Path(args.db or ROOT / cfg["db_path"]))
    for c in catalog.search(con, args.text, args.limit or cfg["search_limit"],
                            cfg["fts_candidates"], cfg["retitle_ratio"]):
        print(f"{c.score:5.1f}  {c.kind:7s} {c.id:>9}  {c.year or '':4}  {c.text}")
    return 0


def _price_warmer(cfg: dict, con, run: Path):
    """Start fetching Discogs prices for named records while naming goes on, if allowed
    ([discogs] warm_while_naming) and a token is set; else None."""
    import os

    if not cfg["discogs"].get("warm_while_naming"):
        return None
    from crategoblin.identify.claude import load_env
    from crategoblin.price import discogs
    from crategoblin.price.warm import Warmer

    load_env(ROOT / ".env")
    if not os.environ.get("DISCOGS_TOKEN"):
        return None
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    client.local = _details(cfg)
    return Warmer(client, con, rank_config(cfg)["album"], log=lambda s: print(s, flush=True),
                  partial=lambda snap: write_partial(run, snap), rank_cfg=rank_config(cfg),
                  every=cfg["ranking"].get("partial_every", 10),
                  first=cfg["ranking"].get("partial_first", 5)).start()


def rank_config(cfg: dict) -> dict:
    rcfg = {k: cfg[k] for k in ("tiers", "flip", "liquidity", "confidence", "price_trust",
                                "album")}
    rcfg["fold_seconds"] = cfg["ranking"]["fold_seconds"]
    rcfg["two_pass"] = cfg.get("two_pass", {})
    rcfg["price_guard"] = cfg.get("price_guard", {})
    rcfg["pressing"] = cfg.get("pressing", {})
    rcfg["good_listen"] = cfg.get("good_listen", {})
    rcfg["sets"] = cfg.get("sets", {})
    # lookups take [album]; the pressings checked per master ride along with it
    rcfg["album"] = {**cfg["album"], **cfg.get("pricing", {}),
                     "formats": cfg.get("formats", {})}
    return rcfg


def write_partial(run: Path, snap) -> None:
    """The best finds so far, for the web page while the run goes on."""
    path = run / "ranked.partial.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([p.__dict__ for p in snap]))
    tmp.replace(path)


def cmd_identify(args: argparse.Namespace) -> int:
    from crategoblin.identify import catalog, ocr

    cfg = config.load()
    run = Path(args.run_dir)
    con = catalog.connect(Path(args.db or ROOT / cfg["catalog"]["db_path"]),
                          cfg.get("formats", {}).get("allowed", ["LP"]))
    t = time.time()
    retitle = {"retitle_ratio": cfg["catalog"]["retitle_ratio"]}
    flip = {"max_upside_down_conf": cfg["identify"].get("max_upside_down_conf", 1.01)}
    use_vlm = args.vlm or cfg["vlm"]["enabled"]
    early = None
    if use_vlm:
        from crategoblin.identify import vlm

        vcfg = {**cfg["vlm"], **retitle, **flip}
        sides_db = cfg["catalog"].get("sides_db")
        if vcfg.get("side_titles") and sides_db and (ROOT / sides_db).exists():
            vcfg["sides_db"] = str(ROOT / sides_db)
        vcfg["answer_cache"] = str(ROOT / cfg["vlm"]["answer_cache"])
        if args.model:
            vcfg["model"] = args.model
        if args.base_url:
            vcfg["base_url"] = args.base_url
        if vcfg.get("read_during_ocr"):
            # the model reads the labels (GPU) while OCR reads the same frames (CPU)
            import threading

            early = threading.Thread(target=vlm.read_all, args=(run, vcfg), daemon=True,
                                     name="cg-vlm-early")
            early.start()
    preds = ocr.identify_run(run, con, {**cfg["identify"], **retitle})
    warmer = _price_warmer(cfg, con, run) if getattr(args, "warm", True) else None
    if warmer:
        warmer.add(preds)
    notes = None
    if cfg.get("store_notes", {}).get("enabled"):  # the shop's stickers, read beside the naming
        import threading

        from crategoblin.identify import storenote

        def read_notes() -> None:
            t0 = time.time()
            engine = ocr.rapidocr_engine(cfg["identify"].get("use_cuda", True))
            near = None
            if use_vlm and cfg["store_notes"].get("ask") and not getattr(args, "quick", False):
                # a closer look where no price was read
                near = vlm.Client({**vcfg, "fill_hole": False,
                                   "image_long_side": cfg["store_notes"].get("ask_side", 1280)},
                                  run / "vlm_cache")
            found = storenote.read_run(run, [p["crop"] for p in preds if p.get("crop")], engine,
                                       cfg["store_notes"], near and near.ask)
            if near:
                near.save()
            print(f"store notes: {len(found)} pictures in {time.time() - t0:.1f}s", flush=True)

        notes = threading.Thread(target=read_notes, daemon=True, name="cg-store-notes")
        notes.start()
    if use_vlm:
        if early:
            early.join()
        preds = vlm.identify_run(run, con, vcfg, preds)
        if (cfg.get("behind") or {}).get("enabled"):  # read again under what stands behind
            from crategoblin.identify import behind, covercheck

            was = {e["crop"]: dict(e) for e in preds if e.get("crop")}
            new = behind.look_again(run, con, preds, ocr._load_cache(run / ocr.CACHE_NAME),
                                    cfg["behind"], {**cfg["identify"], **retitle}, vcfg)
            covercheck.stand_apart(run, preds, [was[e["crop"]] for e in new if e.get("behind")])
            preds.sort(key=lambda e: float(e.get("t") or 0))
        if warmer:
            warmer.add(preds)
        if vcfg.get("sleeve"):  # 45s: loose, plain sleeve or picture sleeve (identify/sleeve.py)
            from crategoblin.identify import sleeve

            print(f"sleeve: {sleeve.mark(run, preds, vcfg)} answered", flush=True)
        # 45s: a sticker, writing or stamp on the label (a live crate's after it closes)
        if vcfg.get("on_label") and not getattr(args, "quick", False):
            from crategoblin.identify import onlabel

            print(f"on the label: {onlabel.mark(run, preds, vcfg)} with something added",
                  flush=True)
        if cfg["identify"].get("handwriting"):  # marker writing never names the record
            from crategoblin.identify import handwriting

            least = cfg["identify"].get("handwriting_min_records", 20)
            print(f"handwriting: {handwriting.mark(run, con, preds, vcfg, least)} covers",
                  flush=True)
        if cfg["identify"].get("printed_company"):
            from crategoblin.identify import printed

            print(f"{printed.drop_other_company(con, preds)} singles not on the company read",
                  flush=True)
    ahead = None
    if use_vlm and cfg.get("moving", {}).get("enabled"):
        import threading

        from crategoblin.identify import moving

        mcfg = {**vcfg, **cfg["moving"]}
        ahead = threading.Thread(target=moving.read_ahead, args=(run, mcfg), daemon=True,
                                 name="cg-moving-early")
        ahead.start()
    use_claude = getattr(args, "claude", False) or cfg["claude"]["enabled"]
    if use_claude:
        from crategoblin.identify import claude

        claude.load_env(ROOT / ".env")
        ccfg = {**cfg["vlm"], **retitle, **flip, **cfg["claude"]}
        ccfg["answer_cache"] = str(ROOT / cfg["claude"]["answer_cache"])
        preds, meter = claude.identify_run(run, con, ccfg, preds,
                                           cfg["budget"]["max_usd_per_video"],
                                           ledger=ROOT / cfg["claude"]["ledger"])
        cost = {"usd_this_run": round(meter.spent, 4), "calls": meter.calls,
                "usd_by_model": {k: round(v, 4) for k, v in meter.by_model.items()}}
        (run / "claude_cost.json").write_text(json.dumps(cost))
        print(f"claude cost: ${meter.spent:.4f}", flush=True)
        for e in preds:
            if e.get("handwriting"):  # nor may the paid model name it from the writing
                handwriting.take_back(e)
    if use_vlm and (cfg["formats"].get("else") if cfg.get("formats") else None):
        from crategoblin.identify import twelve

        print(f"{twelve.mark(con, preds, cfg['formats'])} 12-inch singles named", flush=True)
    if warmer:  # the one in flight is waited for after the names are written
        warmer.halt()
    if cfg["identify"].get("printed_catno"):
        from crategoblin.identify import printed

        moved = printed.settle(con, preds, cfg["identify"], ocr._load_cache(run / ocr.CACHE_NAME))
        print(f"printed numbers and titles moved {moved} names", flush=True)
    if cfg["identify"].get("label_number_picks"):
        from crategoblin.identify import printed

        print(f"label numbers moved {printed.settle_singles(con, preds)} singles", flush=True)
    if cfg["identify"].get("printed_box"):
        from crategoblin.identify import printed

        print(f"{printed.box_sets(con, preds)} discs named after their box set", flush=True)
    if cfg["identify"].get("merge_duplicates"):
        from crategoblin.identify import merge

        glimpses = [p for p in preds if p.get("glimpse")]
        preds = [p for p in preds if not p.get("glimpse")]
        n = len(preds)
        preds = merge.merge_adjacent(preds, cfg["identify"]["merge_max_gap_seconds"],
                                     cfg["identify"]["merge_absorb_unnamed"],
                                     cfg["identify"].get("merge_by_catno", False),
                                     cfg["identify"].get("merge_variants", False), con)
        if cfg["identify"].get("merge_absorb_read"):
            preds = merge.absorb_read(preds, cfg["identify"]["merge_max_gap_seconds"])
        if cfg["identify"].get("merge_print_words"):
            preds = merge.absorb_print(preds, cfg["identify"]["merge_max_gap_seconds"],
                                       cfg["identify"]["merge_print_words"],
                                       cfg["identify"]["merge_print_share"],
                                       cfg["identify"].get("merge_print_alone", False))
        print(f"merged {n - len(preds)} duplicate crops", flush=True)
        n = len(preds)
        preds = merge.add_glimpses(preds, glimpses, cfg["identify"]["merge_max_gap_seconds"],
                                   cfg["identify"].get("glimpse_min_score", 85.0),
                                   cfg["identify"].get("glimpse_min_artist", 85.0),
                                   cfg["identify"].get("merge_variants", False))
        print(f"added {len(preds) - n} records seen only for a moment", flush=True)
    if ahead:  # covers that never held still
        ahead.join()
        n = len(preds)
        preds = moving.add(run, con, preds, mcfg,
                           cfg["identify"].get("glimpse_min_score", 85.0),
                           cfg["identify"].get("glimpse_min_artist", 85.0))
        print(f"added {len(preds) - n} records only seen moving", flush=True)
    from crategoblin.identify import added, ruled
    from crategoblin.price.rank import whole_album

    if use_vlm and cfg.get("unnamed", {}).get("enabled"):  # one record under two names
        from crategoblin.identify import unnamed

        n = unnamed.join_named(run, preds, {**vcfg, **cfg["unnamed"]})
        print(f"{n} names taken off a second look at the record next to it", flush=True)
    if n := whole_album(preds, con, cfg):
        print(f"{n} lone catalog entries named as their album", flush=True)
    video = getattr(args, "video", None)
    if use_vlm and video and cfg.get("clearer", {}).get("enabled") and not getattr(args, "quick", False):
        from crategoblin.identify import clearer  # the frame where a name was read best

        n = clearer.look(run, Path(video), con, preds, cfg["clearer"], {**cfg["identify"], **retitle},
                         vcfg)
        print(f"{len(n)} records took the frame their name was read best on", flush=True)
    preds = ruled.restore(run, preds)  # a re-run: rows with a verdict stay as they were
    preds = added.apply(run, preds)  # records the owner added (JOB/added.json)
    if use_vlm and cfg.get("unnamed", {}).get("enabled"):  # which of the rest are records to list
        from crategoblin.identify import unnamed

        print(f"unnamed: {unnamed.mark(run, preds, {**vcfg, **cfg['unnamed']})}", flush=True)
    default = ("predictions_claude.json" if use_claude else
               "predictions_vlm.json" if use_vlm else "predictions_ocr.json")
    out = Path(args.out) if args.out else run / default
    tmp = out.with_name(out.name + ".tmp")  # read while it runs (web/live.py: named)
    tmp.write_text(json.dumps(preds, indent=1))
    tmp.replace(out)
    if warmer:
        warmer.stop()
    if notes:
        notes.join()
    if not getattr(args, "quick", False):
        from crategoblin.identify import bins, dividers

        bins.write(run, cfg.get("bins") or {})
        dividers.write(run, cfg.get("bins") or {})
    by = {m: sum(1 for p in preds if p.get("method") == m) for m in ("ocr", "vlm")}
    print(f"named {sum(by.values())}/{len(preds)} crops (ocr {by['ocr']}, vlm {by['vlm']}) "
          f"in {time.time() - t:.1f}s -> {out}")
    return 0


def cmd_rank(args: argparse.Namespace) -> int:
    import os

    from crategoblin.identify.claude import load_env
    from crategoblin.price import discogs, rank

    cfg = config.load()
    run = Path(args.run_dir)
    pred_path = Path(args.predictions) if args.predictions else next(
        (run / n for n in ("predictions_claude.json", "predictions_vlm.json",
                           "predictions_ocr.json") if (run / n).exists()), None)
    if pred_path is None:
        print(f"no predictions in {run}; run `cg identify` first")
        return 1
    load_env(ROOT / ".env")
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    client.local = _details(cfg)
    asked_before = client.requests  # the live worker keeps one client across batches
    from crategoblin.price import quest as quest_mod

    lists = quest_mod.Lists()
    try:
        user = os.environ.get("DISCOGS_USER") or client.identity_username()
        lists = quest_mod.load(client, user, cfg.get("quest", {}))
        print(f"want list: {lists.wants} entries", flush=True)
    except discogs.DiscogsError as e:
        print(f"want list unavailable ({e.status}); no Quest badges", flush=True)
    quest = lists.want_masters
    rcfg = rank_config(cfg)
    if args.no_liquidity:
        rcfg["liquidity"] = {**rcfg["liquidity"], "adjust_ranking": False}
    if args.no_guard:
        rcfg["confidence"] = {**rcfg["confidence"], "guard": False}
    preds = json.loads(pred_path.read_text())
    from crategoblin.identify import catalog

    db = ROOT / cfg["catalog"]["db_path"]
    con = catalog.connect(db) if db.exists() else None
    reader = None
    if args.video and rcfg["pressing"].get("read_still"):
        from crategoblin.price.pressing import still_reader

        vcfg = {**cfg["vlm"], "still_long_side": rcfg["pressing"].get("still_long_side", 1280)}
        reader = still_reader(run, Path(args.video), vcfg,
                              cfg["web"].get("still_window_seconds", 1.0) / 2)
    rrcfg = {**cfg.get("read_rows", {}), "fold_seconds": cfg["ranking"].get("fold_seconds", 2.0)}
    from crategoblin.identify import ocr as ocr_mod

    lines = ocr_mod._load_cache(run / ocr_mod.CACHE_NAME)
    for e in preds:  # the upright text of a crop the model read upside down (rank.by_title)
        if e.get("vlm_upside_down") and e.get("crop") in lines:
            e["ocr_upright"] = " | ".join(
                ln["text"] for ln in lines[e["crop"]]
                if ln.get("upside_down", 0.0) < cfg["identify"].get("max_upside_down_conf", 0.95))
            e["ocr_all"] = " | ".join(ln["text"] for ln in lines[e["crop"]])
    named_by_title = rank.by_title(preds, con, rrcfg)
    from crategoblin.identify import storenote

    noted = storenote.load(run)
    storenote.stamp(preds, noted)
    if args.details and named_by_title:
        print(f"{named_by_title} named by the title read")
    out = rank.price_run(client, preds, rcfg, quest, reader=reader,
                         refine=not getattr(args, "rough", False),
                         log=lambda s: print(s, flush=True) if args.details else None,
                         con=con, partial=lambda snap: write_partial(run, snap), every=cfg["ranking"].get("partial_every", 10))
    for p in out:
        quest_mod.mark(p, lists)
    rest = rank.read_rows(preds, out, rrcfg)
    for p in rest:  # a record without a name has its shop's note all the same
        vars(p).update(storenote.settle(noted, [p.crop]))
    out += rest
    sure = [p for p in out if not p.check]
    check = [p for p in out if p.check]
    for i, p in enumerate(sure[: args.limit or None], 1):
        print(rank.line(i, p, args.details))
    if check:
        print("\ncheck these")
        for i, p in enumerate(check, 1):
            print(rank.line(i, p, args.details))
    (run / "ranked.json").write_text(json.dumps([p.__dict__ for p in out], indent=1))
    (run / "ranked.partial.json").unlink(missing_ok=True)
    try:  # Discogs requests this crate has cost, every pricing run added up (accounts.usage)
        used = json.loads((run / "usage.json").read_text())
    except (OSError, ValueError):
        used = {}
    used["discogs_requests"] = int(used.get("discogs_requests", 0)) + client.requests - asked_before
    (run / "usage.json").write_text(json.dumps(used))
    if args.details:
        print(f"{client.requests} Discogs requests, {client.cache_hits} from cache")
    return 0


def export_ratings(db: Path, out: Path, include_stale: bool = False) -> int:
    """Write every thumbs up / down to out.jsonl and out.csv; returns the count. Rows
    carry what was shown when rated (name, price, match confidence, stage, price source),
    where the crop and full still are, and the code version, for later use as eval rows,
    guard tuning or training data. Nothing here touches the answer keys."""
    import csv
    import sqlite3

    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    where = "" if include_stale else "where stale = 0"
    rows = [dict(r) for r in con.execute(f"select * from ratings {where} order by at")]
    con.close()
    for r in rows:
        # wrong, and priced as a common copy: maybe a dearer pressing was missed. Only a
        # note for later learning; nothing changes because of it
        r["possible_missed_find"] = int(r["verdict"] == -1 and bool(r.get("priced_common")))
        r["verdict"] = {1: "good", -1: "wrong", 2: "hold"}.get(r["verdict"], r["verdict"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    with out.with_suffix(".csv").open("w", newline="") as fh:
        if rows:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    return len(rows)


def _named_crops(run: Path, cfg: dict) -> list[str]:
    """Before pricing: the crop each named record will show (rank.records picks the same
    one pricing does), so covers can be straightened while prices are fetched."""
    from crategoblin.price import rank

    pred = next((run / n for n in ("predictions_claude.json", "predictions_vlm.json",
                                   "predictions_ocr.json") if (run / n).exists()), None)
    if pred is None:
        return []
    recs = rank.records(json.loads(pred.read_text()), rank_config(cfg).get("confidence"))
    return list(dict.fromkeys(p.crop for p in recs if p.crop))


def cmd_covers(args: argparse.Namespace) -> int:
    """Straightened cover thumbnails for the web app's list (display only)."""
    from crategoblin.identify import cover, vlm

    cfg = config.load()
    run = Path(args.run_dir)
    out = run / "covers"
    if not cfg["cover"]["straight_thumbs"] or not cfg["vlm"]["enabled"] and not args.vlm:
        out.mkdir(exist_ok=True)
        (out / "index.json").write_text("{}")
        print("covers: plain crops")
        return 0
    vcfg = dict(cfg["vlm"])
    if vcfg.get("answer_cache"):
        vcfg["answer_cache"] = str(ROOT / vcfg["answer_cache"])
    client = vlm.Client(vcfg, run / "vlm_cache")
    try:
        done = cover.make_thumbs(run, client.ask, int(cfg["web"]["thumb_px"]), cfg["cover"],
                                 None if (run / "ranked.json").exists() else _named_crops(run, cfg))
    finally:
        client.save()
    n = sum(v == "straight" for v in done.values())
    print(f"covers: {n} of {len(done)} straightened")
    return 0


def cmd_variants(args: argparse.Namespace) -> int:
    """Notable pressings of a run's sure albums (price/variants.py): run/variants.json. One
    or more finished runs; Discogs answers come from the cache where it has them."""
    import sqlite3

    from crategoblin.identify.claude import load_env
    from crategoblin.price import discogs, variants

    load_env(ROOT / ".env")
    cfg = config.load()
    vcfg = cfg.get("variants") or {}
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    pcfg = {**cfg["pressing"], "common_pressings": cfg["album"].get("common_pressings", 3),
            "formats": cfg.get("formats") or {}, "suggestions": cfg.get("suggestions") or {}}
    db = ROOT / (cfg.get("catalog") or {}).get("details_db", "data/discogs/release-details.db")
    details = sqlite3.connect(f"file:{db}?mode=ro", uri=True) if db.exists() else None
    for d in args.run_dirs:
        run = Path(d)
        pred = next((run / n for n in ("predictions_claude.json", "predictions_vlm.json",
                                       "predictions_ocr.json") if (run / n).exists()), None)
        recs = json.loads((run / "ranked.json").read_text())
        discs: set[str] = set()
        if vcfg.get("picture_disc"):
            from crategoblin.identify import picdisc

            try:
                discs = picdisc.ask(run, recs, {
                    **cfg["vlm"], "answer_cache": str(ROOT / cfg["vlm"]["answer_cache"])})
            except Exception as e:  # noqa: BLE001 - the local model is off: no note, the rest stays
                print(f"picture discs: not asked ({type(e).__name__})")
        got = variants.run(
            client, recs,
            json.loads(pred.read_text()) if pred else [], pcfg,
            cfg.get("price_trust") or {"min_have": 0, "max_listings": -1},
            vcfg.get("kinds") or {}, details, discs=discs) if vcfg.get("enabled", True) else {}
        tmp = run / (variants.FILE + ".tmp")
        tmp.write_text(json.dumps(got))
        tmp.replace(run / variants.FILE)
        n = sum(bool(v.get("options")) for v in got.values())
        print(f"variants: {len(got)} albums, {n} with a notable pressing "
              f"({client.requests} Discogs requests)", flush=True)
    return 0


def cmd_onlabel(args: argparse.Namespace) -> int:
    """Stickers, writing and stamps on the labels of finished 45s runs: run/onlabel.json.
    Nothing else in the run is written."""
    from crategoblin.identify import onlabel

    vcfg = {**config.for_kind(config.load(), "45")["vlm"], "workers": args.workers}
    if vcfg.get("answer_cache"):
        vcfg["answer_cache"] = str(ROOT / vcfg["answer_cache"])
    for d in args.run_dirs:
        run = Path(d)
        rows = json.loads((run / "ranked.json").read_text())
        print(f"{run}: {onlabel.mark(run, rows, vcfg)} of {len(rows)}", flush=True)
    return 0


def cmd_likely(args: argparse.Namespace) -> int:
    """Which unsure names the local model takes for the record in the picture (likely.json)."""
    from crategoblin.identify import likely

    cfg, run = config.load(), Path(args.run_dir)
    vcfg = {**cfg["vlm"], "answer_cache": str(ROOT / cfg["vlm"]["answer_cache"])}
    out = likely.ask(run, json.loads((run / "ranked.json").read_text()), vcfg)
    print(f"likely right: {sum(x['yes'] for x in out.values())} of {len(out)} unsure names")
    return 0


def cmd_covercheck(args: argparse.Namespace) -> int:
    """Compare each unsure record's picture with Discogs' cover of it and of the act's other
    albums (identify/covercheck.py); the ones a cover settles are priced again and go back
    into ranked.json as sure. Nothing the owner ruled on changes."""
    from crategoblin.identify import catalog, covercheck
    from crategoblin.identify.claude import load_env
    from crategoblin.price import art, discogs

    cfg, run = config.load(), Path(args.run_dir)
    ccfg = cfg.get("cover_check") or {}
    if not ccfg.get("enabled"):
        (run / covercheck.FILE).write_text("{}")
        print("cover check: off")
        return 0
    load_env(ROOT / ".env")
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    allowed = cfg["formats"]["allowed"]
    con = catalog.connect(ROOT / cfg["catalog"]["db_path"], allowed)
    ccfg["leave"] = (cfg.get("bins") or {}).get("sections") or []  # words on the dividers
    propose = None
    if ccfg.get("loose_names"):
        from crategoblin.web.fixes import Fixes

        fixes = Fixes(cfg, ROOT, client=client)
        propose = lambda reads, text: fixes.proposals(reads, text, set(allowed))
    settled = covercheck.settle(run, con, client, set(allowed), ccfg, ROOT / ccfg["dir"],
                                art.http_fetch, log=lambda s: print(s, flush=True),
                                only=getattr(args, "only", None), propose=propose)
    if not settled:
        return 0
    rc, priced = _price_apart(run, settled)
    if rc == 0:
        n = covercheck.put_back(run, priced, settled)
        covercheck.remember(run, settled)
        print(f"cover check: {n} records made sure")
    return rc


def cmd_export(args: argparse.Namespace) -> int:
    """A crate's covers and full-size stills into a new folder (export.py)."""
    import time
    from functools import partial

    from crategoblin import export
    from crategoblin.identify import covercheck
    from crategoblin.identify.claude import load_env
    from crategoblin.price import art, discogs
    from crategoblin.video import decode

    cfg, job = config.load(), ROOT / "data/web/jobs" / args.job
    run, t0 = job / "run", time.time()
    if not (run / "ranked.json").is_file():
        print(f"no finished crate {args.job}")
        return 1
    if Path(args.folder).exists():
        print(f"{args.folder} is there already: name a new folder")
        return 1
    ccfg, ecfg = cfg.get("cover_check") or {}, cfg.get("export") or {}
    covers, fetch = ROOT / ccfg["dir"], None
    if not args.kept_only:
        load_env(ROOT / ".env")
        store = covercheck.Covers(discogs.Client(
            cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"]), covers, ccfg, art.http_fetch)

        def fetch(kind: str, rid: str) -> Path | None:
            time.sleep(float(ecfg.get("pause_seconds", 1)))
            return store.path(kind, rid)
    video = next((v for v in sorted(job.glob("video.*")) if v.suffix != ".part"), None)
    n = export.export(json.loads((run / "ranked.json").read_text()), run, args.job,
                      Path(args.folder), ROOT / "data/art", covers, fetch,
                      partial(decode.frame_at, video) if video else None,
                      int(ecfg.get("full_side", 3000)), ecfg.get("site", ""))
    print(f"{args.folder}: {n['stills']} stills ({n['frames']} taken again from the video), "
          f"{n['covers']} covers ({n['fetched']} fetched), {n['unsure']} unsure without one, "
          f"{n['no cover']} with none to be had; {time.time() - t0:.0f} s")
    return 0


def cmd_behind(args: argparse.Namespace) -> int:
    """A finished live crate: the rows read from a record or divider that stands behind the one
    looked at are read again below it (identify/behind.py) and priced again. A live batch is too
    few pictures to tell what stays in view. Nothing the owner ruled on changes."""
    from crategoblin.identify import behind, catalog, covercheck, handwriting, ocr

    cfg, run = config.load(), Path(args.run_dir)
    bcfg = cfg.get("behind") or {}
    if not bcfg.get("enabled"):
        print("behind: off")
        return 0
    recs, keep = json.loads((run / "ranked.json").read_text()), covercheck.ruled(run)
    rows = {r["crop"]: f"{float(r['t']):.1f}" for r in recs if r.get("crop")}
    lines: dict = {}
    for f in (run / ocr.CACHE_NAME, *sorted((run.parent / "live").glob(
            f"b[0-9]*/{ocr.CACHE_NAME}"))):
        if f.exists():
            lines.update(ocr._load_cache(f))
    con = catalog.connect(ROOT / cfg["catalog"]["db_path"], cfg["formats"]["allowed"])
    vcfg = {**cfg["vlm"], "retitle_ratio": cfg["catalog"]["retitle_ratio"],
            "answer_cache": str(ROOT / cfg["vlm"]["answer_cache"])}
    preds = sorted(covercheck.predictions(run).values(), key=lambda e: float(e.get("t") or 0))
    found = behind.look_again(run, con, preds, lines, bcfg, cfg["identify"], vcfg,
                              only={c for c, k in rows.items() if k not in keep})
    if found and cfg["identify"].get("handwriting"):  # a name the shop's note gave: to check
        handwriting.mark(run, con, found, vcfg, cfg["identify"].get("handwriting_min_records", 20))
    found = [{**{k: v for k, v in e.items() if k != "unnamed"}, "row": rows[e["crop"]],
              "join": float(bcfg.get("join", 10))}
             for e in found if e.get("master_id") or e.get("release_id")]
    if not found:
        return 0
    rc, priced = _price_apart(run, found)
    if rc == 0:
        n = covercheck.put_back(run, priced, found)
        covercheck.remember(run, found)
        print(f"behind: {n} rows changed")
    return rc


def _price_apart(run: Path, preds: list[dict]) -> tuple[int, list[dict]]:
    """(exit code, rows) of a few predictions priced by themselves, like a live batch."""
    import shutil

    from crategoblin.identify import storenote

    tmp = run / "apart_rank"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    (tmp / "predictions_vlm.json").write_text(json.dumps(preds, indent=1))
    if (run / storenote.FILE).exists():
        shutil.copy(run / storenote.FILE, tmp / storenote.FILE)
    for e in preds:
        shutil.copy(run / e["crop"], tmp / e["crop"])
    rc = cmd_rank(argparse.Namespace(run_dir=str(tmp), predictions=None, details=False,
                                     no_liquidity=False, no_guard=False, limit=None, video=None))
    rows = json.loads((tmp / "ranked.json").read_text()) if rc == 0 else []
    shutil.rmtree(tmp, ignore_errors=True)
    return rc, rows


def cmd_labelprint(args: argparse.Namespace) -> int:
    """Unnamed and unsure 45s named by the number and a song printed on the label
    (identify/labelprint.py), priced and put back as sure. Nothing the owner ruled on changes."""
    import sqlite3

    from crategoblin.identify import catalog, covercheck, labelprint

    cfg, run = config.load(), Path(args.run_dir)
    pcfg = cfg.get("label_print") or {}
    db = ROOT / cfg["catalog"].get("sides_db", "")
    if not pcfg.get("enabled") or not db.is_file():
        covercheck.save(run / labelprint.FILE, {})
        print("label print: off")
        return 0
    con = catalog.connect(ROOT / cfg["catalog"]["db_path"], cfg["formats"]["allowed"])
    sides = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    settled = labelprint.settle(run, con, sides, pcfg)
    if not settled:
        return 0
    rc, priced = _price_apart(run, settled)
    if rc == 0:
        n = covercheck.put_back(run, priced, settled)
        covercheck.remember(run, settled)
        print(f"label print: {n} records named by their label")
    return rc


def cmd_labelcheck(args: argparse.Namespace) -> int:
    """Which of several pressings a 45 is, by its label beside Discogs' pictures of each
    (identify/labelcheck.py); a pressing that changes is priced again. Nothing the owner ruled
    on changes."""
    from crategoblin.identify import catalog, covercheck, labelcheck, ocr
    from crategoblin.identify.claude import load_env
    from crategoblin.price import art, discogs

    cfg, run = config.load(), Path(args.run_dir)
    lcfg = cfg.get("label_check") or {}
    if not lcfg.get("enabled"):
        covercheck.save(run / labelcheck.FILE, {})
        print("label check: off")
        return 0
    load_env(ROOT / ".env")
    engine: list = []

    def read(pic: Path) -> list[dict]:
        if not engine:
            engine.append(ocr.rapidocr_engine(True, 0))
        return engine[0](pic)

    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    labels = labelcheck.Labels(client, ROOT / lcfg["dir"], lcfg, art.http_fetch, read)
    con = catalog.connect(ROOT / cfg["catalog"]["db_path"], cfg["formats"]["allowed"])
    changed = labelcheck.run(run, con, labels, lcfg, log=lambda s: print(s, flush=True))
    if not changed:
        return 0
    rc, priced = _price_apart(run, changed)
    if rc == 0:
        print(f"label check: {labelcheck.put_back(run, priced, changed)} pressings changed")
    return rc


def cmd_bins(args: argparse.Namespace) -> int:
    """The section on the bin's divider, for crates without a name (bins.json)."""
    from crategoblin.identify import bins, dividers

    cfg = config.load().get("bins") or {}
    for d in args.run_dirs:
        print(f"{d}: {bins.write(Path(d), cfg) or 'no divider'}, "
              f"{len(dividers.write(Path(d), cfg))} pictures of a divider")
    return 0


def cmd_untitled(args: argparse.Namespace) -> int:
    """Which covers without a title are none to look at again (web/untitled.py)."""
    from crategoblin.identify import catalog, covercheck, dividers, ocr, vlm
    from crategoblin.web import untitled

    cfg, run = config.load(), Path(args.run_dir)
    if not cfg["web"].get("untitled_line"):
        print("covers without a title: off")
        return 0
    if cfg.get("kind") == "45":  # LP crates only
        (run / untitled.FILE).write_text("{}")
        return 0
    client = vlm.Client({**cfg["vlm"], "answer_cache": str(ROOT / cfg["vlm"]["answer_cache"]),
                         **cfg["unnamed"], "fill_hole": False}, run / "vlm_cache")
    recs = json.loads((run / "ranked.json").read_text())
    dividers.annotate(run, recs, True)
    ccfg, allowed = cfg["cover_check"], cfg["formats"]["allowed"]
    con = catalog.connect(ROOT / cfg["catalog"]["db_path"], allowed)

    def its_cover(p: Path, r: dict) -> bool:
        name, own = (r["kind"], str(r["id"]), r["artist"], r["title"]), catalog.normalize(r["title"])
        others = [a for a in covercheck.albums(con, r["artist"], set(allowed), int(ccfg["albums"]))
                  if catalog.normalize(a[3]) != own]  # not another entry of the same album
        return covercheck.strip_of(p, name, others, ROOT / ccfg["dir"], ccfg)

    lines = ocr._load_cache(run / ocr.CACHE_NAME)
    for crop, e in covercheck.predictions(run).items():  # read while filming: kept with the name
        if crop not in lines and e.get("ocr_text"):
            lines[crop] = [{"text": x} for x in str(e["ocr_text"]).split(" | ")]
    out = untitled.look(run, recs, lines, client,
                        cfg.get("untitled") or {}, its_cover,
                        lambda text: bool(dividers.tab(text, cfg.get("bins") or {}, cut=True)))
    client.save()
    said = covercheck.ruled(run)  # a row without a name the owner said something about stays as it is
    for r in recs:
        if f"{float(r['t']):.1f}" in said and not (r.get("title") or r.get("artist")):
            out.pop(r.get("crop"), None)
    (run / untitled.FILE).write_text(json.dumps(out, indent=1))
    print(f"covers without a title left out: {out}")
    return 0


def cmd_storenotes(args: argparse.Namespace) -> int:
    """The shop's stickers of a finished run, with the closer look live naming has no time for
    (it shares the vision model's card): the store fields of ranked.json, nothing else."""
    from crategoblin.identify import ocr, storenote, vlm

    cfg, run = config.load(), Path(args.run_dir)
    ncfg = cfg.get("store_notes") or {}
    if not ncfg.get("enabled"):
        print("store notes: off")
        return 0
    f = run / "ranked.json"
    rows = json.loads(f.read_text())
    pred = next((run / n for n in ("predictions_claude.json", "predictions_vlm.json",
                                   "predictions_ocr.json") if (run / n).exists()), None)
    preds = json.loads(pred.read_text()) if pred else []
    near = vlm.Client({**cfg["vlm"], "answer_cache": str(ROOT / cfg["vlm"]["answer_cache"]),
                       "fill_hole": False, "image_long_side": ncfg.get("ask_side", 1280)},
                      run / "vlm_cache") if ncfg.get("ask") else None
    only, had = getattr(args, "only", None), storenote.load(run)
    if getattr(args, "boxes", False):
        n = storenote.place(run, had, ocr.rapidocr_engine(cfg["identify"].get("use_cuda", True)),
                            ncfg, near and near.ask)
        if near:
            near.save()
        rows = json.loads(f.read_text())
        more = storenote.link(rows, preds, had)
        if more:
            tmp = f.with_name("ranked.json.notes.tmp")
            tmp.write_text(json.dumps(rows, indent=1))
            tmp.replace(f)
        print(f"store notes: {n} of {sum(x['price'] is not None for x in had.values())} prices "
              f"have their place; {more} rows linked to another view's")
        return 0
    found = storenote.read_run(run, only or [
        c for e in [*preds, *rows] for c in (e.get("crop"), e.get("alt_crop")) if c],
                               ocr.rapidocr_engine(cfg["identify"].get("use_cuda", True)), ncfg,
                               near and near.ask)
    if only:  # the other pictures keep what was read on them while naming
        found = {**had, **found}
        (run / storenote.FILE).write_text(json.dumps(found, indent=1))
    if near:
        near.save()
    rows = json.loads(f.read_text())  # as it is now: the reading took a minute or two
    n = storenote.fill(rows, preds, found)
    tmp = f.with_name("ranked.json.notes.tmp")
    tmp.write_text(json.dumps(rows, indent=1))
    tmp.replace(f)
    print(f"store notes: a price on {n} of {len(rows)} rows")
    return 0


def cmd_copies(args: argparse.Namespace) -> int:
    """Two copies of one record, each with the shop's own note, as two rows of a finished run
    (identify/copies.py). Nothing the owner ruled on changes."""
    import os

    from crategoblin.identify import copies, covercheck, storenote, vlm
    from crategoblin.identify.claude import load_env
    from crategoblin.price import art, discogs

    cfg, run = config.load(), Path(args.run_dir)
    ncfg, ccfg = cfg.get("store_notes") or {}, cfg["cover_check"]
    if not ncfg.get("copies") or os.environ.get("CG_KIND") == "45":  # a sleeve has no cover
        covercheck.save(run / "copies.json", {"added": 0})
        print("copies: off")
        return 0
    load_env(ROOT / ".env")
    covers = covercheck.Covers(discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"]),
                               ROOT / ccfg["dir"], ccfg, art.http_fetch)
    near = vlm.Client({**cfg["vlm"], "answer_cache": str(ROOT / cfg["vlm"]["answer_cache"]),
                       "fill_hole": False, "image_long_side": ncfg.get("ask_side", 1280)},
                      run / "vlm_cache")
    f = run / "ranked.json"
    rows, found = json.loads(f.read_text()), storenote.load(run)
    n = copies.split(run, rows, list(covercheck.predictions(run).values()), found, covers.path,
                     ccfg, ncfg, near.ask, covercheck.ruled(run))
    near.save()
    if n:
        covercheck.save(run / storenote.FILE, found, 1)
        covercheck.save(f, rows, 1)
    covercheck.save(run / "copies.json", {"added": n})
    print(f"copies: {n} more rows")
    return 0


def cmd_keepers(args: argparse.Namespace) -> int:
    """Keeper scores (and Good listen ratings) for a run's sure records, after pricing:
    run/keepers.json. Reads the Discogs release of each (cached, read-only)."""
    import sqlite3

    from crategoblin.identify.claude import load_env
    from crategoblin.price import discogs, keeper, listen

    cfg = config.load()
    kcfg = cfg.get("keeper") or {}
    run = Path(args.run_dir)
    out = run / keeper.FILE
    recs = json.loads((run / "ranked.json").read_text())
    if not kcfg.get("enabled", True):
        out.write_text("{}")
        print("keepers: off")
        return 0
    load_env(ROOT / ".env")
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    db = ROOT / cfg["catalog"]["db_path"]
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    done: dict[str, dict] = {}
    for r in recs:
        if r.get("check") or not r.get("id"):
            continue
        rid, stand_in = keeper.release_of(r, con)
        if not rid:
            continue
        try:
            rel = client.release(rid)
        except discogs.DiscogsError:
            continue
        want, have = r.get("want") or 0, r.get("have") or 0
        if stand_in and not (want or have):  # nothing was priced, so nothing was counted
            com = rel.get("community") or {}
            want, have = int(com.get("want") or 0), int(com.get("have") or 0)
        mid = r["id"] if r["kind"] == "master" else rel.get("master_id")
        f = keeper.facts(rel, keeper.master_year(con, mid) if mid else None,
                         keeper.artist_masters(con, r.get("artist") or ""))
        s, why = keeper.score(f, want, have, kcfg)
        gl = listen.score(f["rating"], f["votes"], want, cfg.get("good_listen") or {},
                          have, listen.compilation(rel))
        done[f"{r['kind']}-{r['id']}"] = {"keeper": s, "why": why, "rating": f["rating"],
                                         "votes": f["votes"], "good_listen": gl}
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(done))
    tmp.replace(out)
    print(f"keepers: {len(done)} scored ({client.requests} Discogs requests)")
    _gems(run, recs, client, con, cfg, online=True)  # the releases are cached by now
    return 0


def _gems(run: Path, recs: list, client, con, cfg: dict, online: bool = False) -> int:
    """run/gems.json from the cached releases (see price/gems.py). `online`: a line about a
    hidden star not met before may be written (web/who.py); else only lines already kept."""
    import sqlite3

    from crategoblin.price import gems, keeper, stars
    from crategoblin.web import who
    from crategoblin.web.stories import Stories

    gcfg = cfg.get("gems") or {}
    if not gcfg.get("enabled", True):
        gems.write(run, {})
        return 0
    tags = gems.load_tags(ROOT / gcfg.get("tags_path", "data/discogs/gems_tags.json.gz"))
    story_dir = ROOT / (cfg.get("stories") or {}).get("cache_dir", "data/stories")
    st = Stories(cfg, ROOT, client=client) if online and (cfg.get("stories") or {}).get("enabled") \
        else None

    def said(i: int, name: str) -> str:
        try:
            return who.write(st, i, name).get("line") or "" if st else who.line(story_dir, i)
        except Exception as e:  # noqa: BLE001 - a line about a star is never worth a run
            print(f"who: {name} not written ({type(e).__name__})", flush=True)
            return ""

    rule, scfg = None, gcfg.get("stars") or {}
    if scfg.get("auto") and (ROOT / scfg["artists_path"]).exists():
        artists = sqlite3.connect(f"file:{ROOT / scfg['artists_path']}?mode=ro", uri=True)
        fame = stars.vinyl_count(sqlite3.connect(
            f"file:{ROOT / scfg['catalog_path']}?mode=ro", uri=True))

        def rule(rel: dict) -> list[dict]:
            return stars.found([rel], artists, fame, float(scfg["min_releases"]))
    found = gems.for_run(recs, lambda rid: client.get(f"/releases/{rid}", max_age_days=1e6),
                         con, gcfg, tags, story_dir,
                         lambda a: keeper.artist_masters(con, a), who=said, stars=rule)
    gems.write(run, found)
    print(f"gems: {len(found)}")
    return len(found)


def cmd_gems(args: argparse.Namespace) -> int:
    """Gems for finished runs, from cached data only (a backfill; no Discogs requests)."""
    import sqlite3

    from crategoblin.price import discogs

    cfg = config.load()
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"], token="")
    db = ROOT / cfg["catalog"]["db_path"]
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    total = 0
    for d in args.run_dirs:
        run = Path(d)
        if (run / "ranked.json").exists():
            total += _gems(run, json.loads((run / "ranked.json").read_text()), client, con, cfg)
    print(f"gems: {total} in {len(args.run_dirs)} runs ({client.requests} Discogs requests)")
    return 0


def cmd_art(args: argparse.Namespace) -> int:
    """Discogs cover art for a run's sure records (display only): run/art.json."""
    from crategoblin.identify.claude import load_env
    from crategoblin.price import art, discogs

    cfg = config.load()
    acfg = cfg.get("art") or {}
    run = Path(args.run_dir)
    if not acfg.get("enabled", False):
        (run / art.FILE).write_text("{}")
        print("art: off")
        return 0
    load_env(ROOT / ".env")
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    art.run(run, client, acfg, ROOT / acfg.get("dir", "data/art"), int(cfg["web"]["thumb_px"]))
    return 0


def _details(cfg: dict):
    """The dump's release details (identify/details.py) when built, else None."""
    from crategoblin.identify import details

    return details.open_local(cfg, ROOT)


def _guides(run: Path, rows: list[dict], client, cfg: dict) -> int:
    """run/guides.json: the guided check of each open Check pressing row, and the one on
    demand of each other album with a dearer pressing (price/guide.py), from cached Discogs
    data and the dump's release details. How many rows have one."""
    from crategoblin.price import formats, guide, pressing
    from crategoblin.price.rank import _versions

    pc = cfg.get("pressing") or {}
    if not pc.get("guide", True):
        return 0
    if getattr(client, "local", None) is None:
        client.local = _details(cfg)
    release = (client.local.release if client.local is not None else (lambda _id: None))
    try:
        found = json.loads((run / "variants.json").read_text())
    except (OSError, ValueError):
        found = {}
    got = {}
    for r in rows:
        key = f"{float(r['t']):.1f}"
        if (r.get("kind") != "master" or r.get("check")
                or not guide.editions_of(r, found.get(key)).get("up")):
            continue
        try:
            vs = _versions(client, r["id"])
        except Exception as e:  # noqa: BLE001 - no versions list, no guide
            print(f"guide: no versions for master {r['id']}: {e}", flush=True)
            continue
        ps = pressing.vinyl(vs, formats.for_versions(vs, pc.get("formats")))

        def value(q):  # a twin's sold-based figure: one free Discogs read, cached
            pressing.sold(client, q, pc)
            return q.sold

        g = guide.for_row(r, ps, release, pc, ROOT, value, found.get(key))
        if g is not None:
            got[key] = g
    for r, key in _renamed(run, cfg):  # the albums the owner picked in place of the app's
        try:
            vs = _versions(client, r["id"])
            found_r = _variants_of(client, r, cfg)
        except Exception as e:  # noqa: BLE001 - no versions list, no guide
            print(f"guide: no versions for master {r['id']}: {e}", flush=True)
            continue
        ps = pressing.vinyl(vs, formats.for_versions(vs, pc.get("formats")))

        def value(q):
            pressing.sold(client, q, pc)
            return q.sold

        g = guide.for_row(r, ps, release, pc, ROOT, value, found_r)
        if g is not None:
            got[key] = g
    tmp = run / (guide.RUN_FILE + ".tmp")
    tmp.write_text(json.dumps(got, indent=1))
    tmp.replace(run / guide.RUN_FILE)
    return len(got)


def _renamed(run: Path, cfg: dict) -> list[tuple[dict, str]]:
    """The rows of this run whose album the owner picked by Fix match (a Discogs master,
    Wrong then picked): (the picked album as a row, its row key). From the box's answers."""
    import sqlite3

    db = ROOT / (cfg.get("web") or {}).get("data_dir", "data/web") / "jobs.db"
    if not db.exists():
        return []
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute("select rkey, pick from ratings where job = ? and verdict = -1 "
                           "and pick like 'm%'", (run.parent.name,)).fetchall()
    except sqlite3.Error:
        rows = []
    finally:
        con.close()
    out = []
    for k, pick in rows:
        mid = pick[1:]
        if mid.isdigit():
            out.append(({"t": float(k), "kind": "master", "id": int(mid), "check": False,
                         "picked": True}, k))
    return out


def _variants_of(client, r: dict, cfg: dict) -> dict:
    """The notable pressings of one album (price/variants.py), as `cg variants` measures them."""
    import sqlite3

    from crategoblin.price import variants

    pcfg = {**cfg["pressing"], "common_pressings": cfg["album"].get("common_pressings", 3),
            "formats": cfg.get("formats") or {}, "suggestions": cfg.get("suggestions") or {}}
    db = ROOT / (cfg.get("catalog") or {}).get("details_db", "data/discogs/release-details.db")
    details = sqlite3.connect(f"file:{db}?mode=ro", uri=True) if db.exists() else None
    got = variants.run(client, [r], [], pcfg,
                       cfg.get("price_trust") or {"min_have": 0, "max_listings": -1},
                       (cfg.get("variants") or {}).get("kinds") or {}, details)
    return got.get(f"{float(r['t']):.1f}") or {}


def cmd_guides(args: argparse.Namespace) -> int:
    """Guided pressing checks for finished runs (cached data; no ranking again)."""
    from crategoblin.price import discogs

    cfg = config.load()
    client = discogs.Client(cfg["discogs"], ROOT / cfg["discogs"]["cache_dir"])
    client.local = _details(cfg)
    for d in args.run_dir:
        run = Path(d)
        try:  # a guide never fails a crate
            rows = json.loads((run / "ranked.json").read_text())
            print(f"{run}: {_guides(run, rows, client, cfg)} guides", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"{run}: no guides: {e}", flush=True)
    return 0


def cmd_details_build(args: argparse.Namespace) -> int:
    """The release-details side table from the Discogs releases dump (identify/details.py)."""
    from crategoblin.identify import catalog, details

    cfg = config.load()
    dump = Path(args.releases) if args.releases else catalog.latest_dump(
        ROOT / "data/discogs", "releases")
    details.build(ROOT / cfg["catalog"]["details_db"], dump)
    return 0


def cmd_sides_build(args: argparse.Namespace) -> int:
    """The 7-inch side-title table from the Discogs releases dump (identify/sides.py)."""
    from crategoblin.identify import catalog, sides

    cfg = config.load()
    dump = Path(args.releases) if args.releases else catalog.latest_dump(
        ROOT / "data/discogs", "releases")
    out = Path(args.out) if args.out else ROOT / cfg["catalog"]["sides_db"]
    sides.build(out, dump)
    return 0


def cmd_artists_build(args: argparse.Namespace) -> int:
    """The alias / group-member table from the Discogs artists dump (identify/artists.py)."""
    from crategoblin.identify import artists, catalog

    cfg = config.load()
    dump = Path(args.artists) if args.artists else catalog.latest_dump(
        ROOT / "data/discogs", "artists")
    out = Path(args.out) if args.out else ROOT / cfg["catalog"]["artists_db"]
    artists.build(out, dump)
    return 0


def cmd_stills(args: argparse.Namespace) -> int:
    """Every record's full-size still, made once when a crate finishes, so viewing the
    Review page or a sheet never starts a decoder (web/still.py; on-demand stays the
    fallback). Several at once, inside the box-wide decoder slots."""
    from concurrent.futures import ThreadPoolExecutor

    from crategoblin.web import still

    cfg = config.load()
    web, vcfg = cfg.get("web") or {}, cfg.get("video") or {}
    run, video = Path(args.run_dir), Path(args.video)
    f = run / "ranked.json"
    rows = json.loads(f.read_text()) if f.exists() else []
    crops = sorted({r["crop"] for r in rows if r.get("crop")})

    def one(crop: str) -> bool:
        return still.make(video, run, crop, run / "stills" / crop,
                          float(web.get("still_window_seconds", 1.0)) / 2,
                          int(web.get("still_quality", 92)),
                          pick_width=int(web.get("still_pick_width", 0)),
                          max_change=float(web.get("still_max_change", 0))) is not None

    with ThreadPoolExecutor(int(vcfg.get("max_ffmpeg", 8))) as ex:
        made = sum(ex.map(one, crops))
    (run / "stills").mkdir(parents=True, exist_ok=True)
    (run / "stills" / "done.json").write_text(json.dumps({"records": len(crops), "made": made}))
    print(f"stills: {made} of {len(crops)}")
    return 0


def cmd_shiny_build(args: argparse.Namespace) -> int:
    """The Shiny side table from the Discogs releases dump (vinyl only)."""
    from crategoblin.price import shiny

    cfg = config.load()
    out = Path(args.out) if args.out else ROOT / cfg["shiny"]["db_path"]
    shiny.build(Path(args.releases), out, log=lambda s: print(s, flush=True))
    return 0


def cmd_gems_build(args: argparse.Namespace) -> int:
    from crategoblin.price import gems

    cfg = config.load()
    out = Path(args.out) if args.out else ROOT / (cfg.get("gems") or {}).get(
        "tags_path", "data/discogs/gems_tags.json.gz")
    gems.build(Path(args.releases), out, log=lambda s: print(s, flush=True))
    return 0


def cmd_ratings(args: argparse.Namespace) -> int:
    cfg = config.load()
    db = ROOT / cfg["web"]["data_dir"] / "jobs.db"
    out = Path(args.out) if args.out else ROOT / "data" / "ratings" / "ratings"
    n = export_ratings(db, out, args.stale)
    print(f"{n} ratings -> {out.with_suffix('.jsonl')} and .csv")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    """Write a crate's Review verdicts as answer-key rows (see web/review.py)."""
    from crategoblin.web import review

    cfg = config.load()
    root = ROOT / cfg["web"]["data_dir"]
    run = root / "jobs" / args.job / "run"
    if not (run / "ranked.json").exists():
        print(f"no finished crate {args.job}", file=sys.stderr)
        return 1
    out = Path(args.out) if args.out else ROOT / "data" / "review" / f"{args.job}.csv"
    n = review.export(root / "jobs.db", run, args.job, out)
    print(f"{n} verdicts -> {out}")
    return 0


def cmd_cases(args: argparse.Namespace) -> int:
    """Run the regression cases (eval/cases, offline from eval/fixtures), or export the
    app's "Flag as missed value" marks to turn into new ones."""
    from crategoblin import cases

    cfg = config.load()
    if args.what == "export":
        out = Path(args.out) if args.out else ROOT / "data" / "cases" / "missed-value.csv"
        n = cases.export(ROOT / cfg["web"]["data_dir"] / "jobs.db", out)
        print(f"{n} flagged record(s) -> {out}")
        return 0
    got = []
    for c in cases.load(ROOT):
        if args.kind and c["kind"] != args.kind:
            continue
        ok, bad = cases.run(ROOT, cfg, c)
        if c.get("open"):  # a known miss, kept to measure a fix by: not counted
            print(f"{'FIXED' if ok else 'OPEN'}  {c['kind']:<14} {c['id']}")
            continue
        got.append((c, ok))
        print(f"{'PASS' if ok else 'FAIL'}  {c['kind']:<14} {c['id']}")
        for b in bad:
            print(f"      {b}")
    n, passed = len(got), sum(ok for _, ok in got)
    print(f"{passed} of {n} cases pass")
    if args.name:
        board = Path(args.scoreboard)
        when = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
        failing = ", ".join(c["id"] for c, ok in got if not ok) or "none"
        with open(board, "a") as f:
            f.write(f"| {when} | {args.name} | {n} cases | - | - | - | - | - | cases: "
                    f"{passed} of {n} pass; failing: {failing} |\n")
        print(f"logged to {board}")
    return 0 if passed == n else 1


def cmd_refresh(args: argparse.Namespace) -> int:
    """Nightly: refresh the Discogs prices of albums already seen (price/refresh.py); one
    summary line. Read-only; skipped while the app is busy."""
    from crategoblin.price import refresh
    from crategoblin.price.discogs import Client

    cfg = config.load()
    rcfg = cfg.get("refresh") or {}
    if not rcfg.get("enabled", False) and not args.force:
        print("refresh: off ([refresh] enabled = false)")
        return 0
    dcfg = cfg["discogs"]
    client = Client(dcfg, ROOT / dcfg.get("cache_dir", "data/discogs_api"))
    web = ROOT / "data" / "web"
    got = refresh.run(client, web / "jobs", web / "jobs.db",
                      {**rcfg, **({"budget": args.budget} if args.budget else {})})
    print("refresh: " + " ".join(f"{k}={v}" for k, v in got.items()), flush=True)
    cmd_keycheck(args)  # nightly too: a report in data/web/keycheck.txt on a mismatch
    day = str(rcfg.get("keyweek_day", "Sun"))
    if day and time.strftime("%a") == day:  # once a week: every key re-scored (docs/keyweek.md)
        cmd_keyweek(args)
    return 0


def cmd_keycheck(args: argparse.Namespace) -> int:
    """pmg's answers in the answer keys against what the app shows (web/keycheck.py). Exit 1
    and a report in data/web/keycheck.txt on a mismatch."""
    import shutil
    import tempfile

    from crategoblin.web import keycheck

    tmp = Path(tempfile.mkdtemp(prefix="cg-keycheck-"))
    try:
        n, bad, gone = keycheck.run(config.load(), ROOT, tmp / "live")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    report = ROOT / "data" / "web" / "keycheck.txt"
    line = f"keycheck: {n} answers of pmg's, {len(bad)} not in the app, {len(gone)} spans with no row"
    print(line, flush=True)
    for x in bad:
        print("  " + x)
    if bad:
        report.write_text("\n".join([time.strftime("%Y-%m-%d %H:%M"), line, *bad, ""]))
    elif report.exists():
        report.unlink()
    return 1 if bad else 0


WORSE = {("right", "wrong"), ("right", "unnamed"), ("right", "missed"), ("wrong", "missed"),
         ("unnamed", "missed")}


def keyweek_rows(root: Path, cfg: dict) -> dict:
    """Every answer-key row's outcome on the app's latest finished upload of its video:
    {video: {"job", "rows": {t_start: [outcome, "artist - title"]}, "summary"}}."""
    import sqlite3

    ev = cfg["eval"]
    db = sqlite3.connect(f"file:{root}/data/web/jobs.db?mode=ro", uri=True)
    latest: dict[str, str] = {}
    for jid, name in db.execute("select id, name from jobs where deleted_at is null and "
                                "status = 'done' order by coalesce(finished, created)"):
        latest[Path(name or "").stem] = jid
    db.close()
    out = {}
    for f in sorted((root / "eval" / "truth").glob("*.csv")):
        jid = latest.get(f.stem)
        ranked = root / "data" / "web" / "jobs" / str(jid) / "run" / "ranked.json"
        if not jid or not ranked.exists():
            continue
        truth = evalscore.load_truth(f)
        rows: dict = {}
        s = evalscore.score(truth, evalscore.load_predictions(ranked), ev["time_slack_seconds"],
                            ev["fuzzy_match_threshold"], rows)
        out[f.stem] = {"job": jid, "summary": {k: s.summary()[k] for k in ("right", "wrong", "found")},
                       "rows": {f"{truth[i].t_start:g}": [o, f"{truth[i].artist} - {truth[i].title}"]
                                for i, o in rows.items()}}
    return out


def keyweek_worse(old: dict, new: dict) -> list[str]:
    """Rows whose outcome got worse from one run to the next, one line each."""
    lines = []
    for video, n in sorted(new.items()):
        o = (old.get(video) or {}).get("rows") or {}
        for t, (now, name) in sorted(n["rows"].items(), key=lambda x: float(x[0])):
            was = (o.get(t) or [None])[0]
            if (was, now) in WORSE:
                lines.append(f"{video} {float(t):.1f}s {name}: {was} -> {now} (job {n['job']})")
    return lines


def cmd_keyweek(args: argparse.Namespace) -> int:
    """Re-score every answer key on what the app shows now, keep the result under
    data/keyweek/, and list each row that got worse since the last run (exit 1 if any)."""
    d = ROOT / "data" / "keyweek"
    d.mkdir(parents=True, exist_ok=True)
    runs = sorted(d.glob("20*.json"))
    old = json.loads(runs[-1].read_text()) if runs else {}
    new = keyweek_rows(ROOT, config.load())
    when = time.strftime("%Y-%m-%d-%H%M")
    (d / f"{when}.json").write_text(json.dumps(new, indent=1))
    worse = keyweek_worse(old, new)
    right = sum(v["summary"]["right"] for v in new.values())
    wrong = sum(v["summary"]["wrong"] for v in new.values())
    line = (f"keyweek {when}: {len(new)} keys, {right} right, {wrong} wrong; "
            f"{len(worse)} rows worse than {runs[-1].stem if runs else 'nothing (first run)'}")
    print(line)
    for x in worse:
        print("  " + x)
    (d / "latest.txt").write_text("\n".join([line, *worse, ""]))
    return 1 if worse else 0


def cmd_rule(args: argparse.Namespace) -> int:
    """Enter an answer pmg gave in chat, the one way: the app's own /rate and /mark, as a tap
    in Review would (it prices a pick too), marked with where it came from. Then the answer
    key follows the app (docs/deploy.md)."""
    import urllib.parse
    import urllib.request

    web = config.load()["web"]
    lan = web.get("lan_listen") or []
    base = (web.get("rule_url") or (f"http://{lan[0]}:{web.get('lan_port', 8797)}" if lan
                                    else "")).rstrip("/")
    if not base:
        print("rule: no [web] rule_url or lan_listen (the site overlay, CG_CONFIG_OVERLAY)")
        return 2
    if not args.origin.startswith("pmg "):
        print('rule: --origin says where it came from, e.g. "pmg chat 2026-12-18"')
        return 2
    rkey = f"{float(args.t):.1f}"

    def post(path: str, **form) -> None:
        body = urllib.parse.urlencode({"rkey": rkey, **form}).encode()
        with urllib.request.urlopen(urllib.request.Request(
                f"{base}/jobs/{args.job}/{path}", data=body, method="POST"), timeout=30) as r:
            print(f"rule: {args.job} {rkey} {path} {form} -> {r.status}")
    if args.right:
        post("rate", verdict="1", origin=args.origin)
    elif args.name or args.pick:
        post("rate", verdict="-1", correction=args.name or "", pick=args.pick or "",
             origin=args.origin)
    if args.row:
        post("mark", name="row", value=args.row)
    if args.pressing:
        post("mark", name="pressing", value=args.pressing)
    if args.note:
        post("mark", name="note", value="1", note=f"{args.note} ({args.origin})")
    return 0


def cmd_guard(args: argparse.Namespace) -> int:
    """A batch job under the memory guard (crategoblin/guard.py)."""
    from crategoblin import guard

    cmd = args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd
    if not cmd:
        print("usage: cg guard -- <command> ...")
        return 2
    return guard.run(cmd, config.load(), serial=not args.parallel, resource=args.resource)


def cmd_unknown(args: argparse.Namespace) -> int:
    """Every saved unknown cover as images plus unknown.csv (see web/unknown.py)."""
    import sqlite3

    from crategoblin.web import unknown

    cfg = config.load()
    root = ROOT / cfg["web"]["data_dir"]
    out = Path(args.out) if args.out else ROOT / "data" / "unknown"
    db = sqlite3.connect(root / "jobs.db")
    try:
        n = unknown.export(root, db, out)
    finally:
        db.close()
    print(f"{n} unknown covers -> {out}")
    return 0


def cmd_deleted(args: argparse.Namespace) -> int:
    """List what was deleted in the web app, or bring a visit or crate back."""
    import sqlite3
    import time as _time

    from crategoblin.web.store import Store
    from crategoblin.web.visits import Visits

    cfg = config.load()
    root = ROOT / cfg["web"]["data_dir"]
    if not (root / "jobs.db").exists():
        print("no web data")
        return 1
    store = Store(root)
    visits = Visits(store)
    if args.restore:
        if visits.restore(args.restore):
            print(f"visit {args.restore} restored")
            return 0
        job = store.get(args.restore)
        if job and job.deleted_at:
            store.update(job.id, deleted_at=None)
            print(f"crate {job.id} restored")
            return 0
        print(f"nothing deleted with id {args.restore}")
        return 1
    when = lambda t: _time.strftime("%Y-%m-%d %H:%M", _time.localtime(t))
    for vid, _owner, name, at, n in visits.deleted():
        print(f"visit {vid}  {name or '(unnamed)'}  {n} crates  deleted {when(at)}")
    with sqlite3.connect(f"file:{root / 'jobs.db'}?mode=ro", uri=True) as con:
        rows = con.execute(
            "select j.id, j.name, j.deleted_at from jobs j left join crates c on c.job = j.id "
            "left join visits v on v.id = c.visit where j.deleted_at is not null and "
            "(v.deleted_at is null or v.deleted_at != j.deleted_at)").fetchall()
    for jid, name, at in rows:
        print(f"crate {jid}  {name}  deleted {when(at)}")
    return 0


def _keep_open() -> None:
    """In a long-lived process: open the OCR engine, the catalog and the Discogs client
    once and hand the same ones to every later `cmd_identify` / `cmd_rank` call."""
    from crategoblin.identify import catalog, ocr
    from crategoblin.price import discogs

    engines, cats, clients = {}, {}, {}
    make_engine, make_cat, make_client = ocr.rapidocr_engine, catalog.connect, discogs.Client

    def engine(*a, **k):
        key = repr((a, sorted(k.items())))
        if key not in engines:
            engines[key] = make_engine(*a, **k)
        return engines[key]

    def connect(db_path, allowed=None):
        key = (str(db_path), tuple(allowed or ()))
        if key not in cats:
            cats[key] = make_cat(db_path, allowed)
        return cats[key]

    def client(cfg, cache_dir, *a, **k):
        key = (json.dumps(cfg, sort_keys=True, default=str), str(cache_dir), a, repr(k))
        if key not in clients:
            clients[key] = make_client(cfg, cache_dir, *a, **k)
        return clients[key]

    ocr.rapidocr_engine, catalog.connect, discogs.Client = engine, connect, client


def cmd_live_worker(args: argparse.Namespace) -> int:
    """Name and price batches of live stills, one request per stdin line, for the web app
    (web/live.py): {"run": batch folder, "kind": "lp" or "45", "vlm": bool, "do": "name",
    "price" or both}. Answers each
    with one line '@@live {"ok": ...}' after the batch's ranked.json is written. Local
    naming only: the Claude fallback comes with the crate's full video."""
    import contextlib
    import os
    import traceback

    _keep_open()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            run = Path(req["run"])
            if req.get("kind") == "45":
                os.environ["CG_KIND"] = "45"
            else:
                os.environ.pop("CG_KIND", None)
            do = req.get("do", "")  # "name" or "price": the other half is another process's
            with contextlib.redirect_stdout(sys.stderr):
                if do == "check":  # a possible find: what a closed crate gets, for it alone
                    a = argparse.Namespace(run_dir=str(run), only=req.get("only") or [])
                    if req.get("kind") != "45":
                        cmd_covercheck(a)
                    cmd_storenotes(a)
                elif do not in ("price", "rough"):
                    cmd_identify(argparse.Namespace(run_dir=str(run), out=None, db=None,
                                                    vlm=bool(req.get("vlm", True)), claude=False,
                                                    model=None, base_url=None, quick=True,
                                                    warm=do != "name"))
                pred = next((run / n for n in ("predictions_vlm.json", "predictions_ocr.json")
                             if (run / n).exists()), None)
                if do not in ("name", "check"):
                    cmd_rank(argparse.Namespace(run_dir=str(run), predictions=str(pred) if pred
                                                else None, details=True, no_liquidity=False,
                                                no_guard=False, limit=None, video=None,
                                                rough=do == "rough"))
            print("@@live " + json.dumps({"ok": True}), flush=True)
        except Exception as e:  # noqa: BLE001 - answer and wait for the next batch
            traceback.print_exc(file=sys.stderr)
            print("@@live " + json.dumps({"ok": False, "error": str(e)[:300]}), flush=True)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from crategoblin.identify.claude import load_env
    from crategoblin.web.app import serve

    load_env(ROOT / ".env")  # names only matter here (Discogs linking: DISCOGS_CONSUMER_*)
    cfg = config.load()
    if args.port:
        cfg["web"]["port"] = args.port
    print(f"crategoblin on http://{cfg['web']['host']}:{cfg['web']['port']}", flush=True)
    serve(cfg, ROOT)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="cg", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    lab = sub.add_parser("label", help="write timestamped contact sheets for labeling")
    lab.add_argument("video")
    lab.add_argument("--out", default="data/sheets")
    lab.add_argument("--fps", type=float, default=2.0)
    lab.set_defaults(fn=cmd_label)

    seg = sub.add_parser("segment", help="find one frame per record shown")
    seg.add_argument("video")
    seg.add_argument("--out", default="data/run")
    seg.add_argument("--no-crops", action="store_true", help="skip saving full-size frames")
    seg.set_defaults(fn=cmd_segment)

    ev = sub.add_parser("eval", help="score predictions against an answer key")
    ev.add_argument("--truth", default=str(ROOT / "eval/truth/IMG_5926.csv"))
    ev.add_argument("--predictions", help="predictions JSON; omit to score an empty run")
    ev.add_argument("--name", help="log this run to the scoreboard under this name")
    ev.add_argument("--note", default="")
    ev.add_argument("--scoreboard", default=str(ROOT / "eval/scoreboard.md"))
    ev.set_defaults(fn=cmd_eval)

    idx = sub.add_parser("index-discogs", help="build the local Discogs catalog from dumps")
    idx.add_argument("--masters", help="masters dump; default: newest in the dump dir")
    idx.add_argument("--releases", help="releases dump; default: newest in the dump dir")
    idx.add_argument("--no-releases", action="store_true", help="index masters only")
    idx.add_argument("--db", help="output database; default from config.toml")
    idx.set_defaults(fn=cmd_index_discogs)

    cs = sub.add_parser("catalog-search", help="search the local Discogs catalog")
    cs.add_argument("text")
    cs.add_argument("--limit", type=int)
    cs.add_argument("--db")
    cs.set_defaults(fn=cmd_catalog_search)

    rk = sub.add_parser("rank", help="price a run's named records and rank them")
    rk.add_argument("run_dir")
    rk.add_argument("--predictions", help="default: the newest predictions file in RUN_DIR")
    rk.add_argument("--details", action="store_true", help="want/have, for sale, price source")
    rk.add_argument("--no-liquidity", action="store_true",
                    help="rank by value alone (ignore [liquidity] adjust_ranking)")
    rk.add_argument("--no-guard", action="store_true",
                    help="rank unsure matches by price too (ignore [confidence] guard)")
    rk.add_argument("--limit", type=int, help="show only the top N")
    rk.add_argument("--video", help="the run's video: lets the pressing check read the "
                    "catalog number off a record's full-size still")
    rk.set_defaults(fn=cmd_rank)

    sv = sub.add_parser("serve", help="run the web app (upload, progress, results)")
    sv.add_argument("--port", type=int, help="default: [web] port")
    sv.set_defaults(fn=cmd_serve)

    sb = sub.add_parser("shiny-build", help="Shiny side table from the releases dump")
    sb.add_argument("releases", help="discogs_*_releases.xml.gz")
    sb.add_argument("--out", help="default [shiny] db_path")
    sb.set_defaults(fn=cmd_shiny_build)

    ar = sub.add_parser("art", help="Discogs cover art for a run's sure records (display)")
    ar.add_argument("run_dir")
    ar.set_defaults(fn=cmd_art)

    db_ = sub.add_parser("details-build", help="release details side table from the dump")
    db_.add_argument("--releases", default="")
    db_.set_defaults(fn=cmd_details_build)

    sb = sub.add_parser("sides-build", help="7-inch side titles side table from the dump")
    sb.add_argument("--releases", default="")
    sb.add_argument("--out", default="", help="default: [catalog] sides_db")
    sb.set_defaults(fn=cmd_sides_build)

    ab = sub.add_parser("artists-build", help="alias / group-member table from the dump")
    ab.add_argument("--artists", default="")
    ab.add_argument("--out", default="", help="default: [catalog] artists_db")
    ab.set_defaults(fn=cmd_artists_build)

    st = sub.add_parser("stills", help="every record's full-size still, made once (after rank)")
    st.add_argument("run_dir")
    st.add_argument("--video", required=True)
    st.set_defaults(fn=cmd_stills)

    lk = sub.add_parser("likely", help="unsure names the local model agrees with (after rank)")
    lk.add_argument("run_dir")
    lk.set_defaults(fn=cmd_likely)

    vc = sub.add_parser("covercheck", help="settle unsure names by their cover (after rank)")
    vc.add_argument("run_dir")
    vc.set_defaults(fn=cmd_covercheck)

    bh = sub.add_parser("behind", help="read again what was read off a record standing behind")
    bh.add_argument("run_dir")
    bh.set_defaults(fn=cmd_behind)
    pr = sub.add_parser("labelprint", help="name unsure 45s by number and song printed (after rank)")
    pr.add_argument("run_dir")
    pr.set_defaults(fn=cmd_labelprint)
    lc = sub.add_parser("labelcheck", help="which pressing a 45 is, by its label (after rank)")
    lc.add_argument("run_dir")
    lc.set_defaults(fn=cmd_labelcheck)

    bn = sub.add_parser("bins", help="the section on the bin's divider, as the crate's name")
    bn.add_argument("run_dirs", nargs="+")
    bn.set_defaults(fn=cmd_bins)

    sn = sub.add_parser("storenotes", help="the shop's stickers on a finished run's rows")
    sn.add_argument("run_dir")
    sn.add_argument("--boxes", action="store_true", help="only find again where each price stands, "
                    "for a run read before that was kept: no row, price or note changes")
    sn.set_defaults(fn=cmd_storenotes)

    cs = sub.add_parser("copies", help="two copies of one record, a note on each, as two rows")
    cs.add_argument("run_dir")
    cs.set_defaults(fn=cmd_copies)

    xp = sub.add_parser("export", help="a crate's covers and full-size stills into a new folder")
    xp.add_argument("job")
    xp.add_argument("folder")
    xp.add_argument("--kept-only", action="store_true", help="ask Discogs for nothing")
    xp.set_defaults(fn=cmd_export)

    ut = sub.add_parser("untitled", help="which covers without a title are none to look at again")
    ut.add_argument("run_dir")
    ut.set_defaults(fn=cmd_untitled)

    kp = sub.add_parser("keepers", help="keeper scores for a run's sure records (after rank)")
    kp.add_argument("run_dir")
    kp.set_defaults(fn=cmd_keepers)
    ol = sub.add_parser("onlabel", help="stickers and writing on the labels of finished 45s runs")
    ol.add_argument("run_dirs", nargs="+")
    ol.add_argument("--workers", type=int, default=2)
    ol.set_defaults(fn=cmd_onlabel)
    va = sub.add_parser("variants", help="foreign, promo and misprint pressings of finished runs")
    va.add_argument("run_dirs", nargs="+")
    va.set_defaults(fn=cmd_variants)
    gp = sub.add_parser("gems", help="gems for finished runs, from cached data only")
    gp.add_argument("run_dirs", nargs="+")
    gp.set_defaults(fn=cmd_gems)
    gb = sub.add_parser("gems-build", help="genre/style counts for gems from the releases dump")
    gb.add_argument("releases")
    gb.add_argument("--out", default=None)
    gb.set_defaults(fn=cmd_gems_build)

    co = sub.add_parser("covers", help="straightened cover thumbnails for the web list")
    co.add_argument("run_dir")
    co.add_argument("--vlm", action="store_true", help="use the local model even if off")
    co.set_defaults(fn=cmd_covers)

    rv = sub.add_parser("review", help="verdicts given on the web app's Review page")
    rv_sub = rv.add_subparsers(dest="what", required=True)
    rx = rv_sub.add_parser("export", help="write a crate's verdicts as answer-key rows")
    rx.add_argument("job", help="the crate's job id")
    rx.add_argument("--out", help="CSV path (default data/review/JOB.csv)")
    rx.set_defaults(fn=cmd_review)
    ca = sub.add_parser("cases", help="regression cases (eval/cases): run them offline, "
                        "or export the app's missed-value flags")
    ca.add_argument("what", nargs="?", choices=["run", "export"], default="run")
    ca.add_argument("--kind", help="only this kind: missed-value, pressing-link, wrong-match")
    ca.add_argument("--name", help="log the result to the scoreboard under this name")
    ca.add_argument("--scoreboard", default=str(ROOT / "eval/scoreboard.md"))
    ca.add_argument("--out", help="export: CSV path (default data/cases/missed-value.csv)")
    ca.set_defaults(fn=cmd_cases)
    rf = sub.add_parser("refresh", help="nightly: refresh prices of albums already seen")
    rf.add_argument("--budget", type=int, default=0, help="most requests this run")
    rf.add_argument("--force", action="store_true", help="run even with [refresh] off")
    rf.set_defaults(fn=cmd_refresh)
    gu = sub.add_parser("guides", help="guided pressing checks for finished runs (cached data)")
    gu.add_argument("run_dir", nargs="+")
    gu.set_defaults(fn=cmd_guides)
    kc = sub.add_parser("keycheck", help="pmg's answers in the answer keys are in the app")
    kc.set_defaults(fn=cmd_keycheck)
    kw = sub.add_parser("keyweek", help="re-score every answer key; list rows worse than last time")
    kw.set_defaults(fn=cmd_keyweek)
    ru = sub.add_parser("rule", help="enter an answer pmg gave in chat, through the app")
    ru.add_argument("job")
    ru.add_argument("t", help="the row's time in seconds, e.g. 86.4")
    ru.add_argument("--origin", required=True, help='e.g. "pmg chat 2026-12-18"')
    ru.add_argument("--right", action="store_true", help="the app's name is right")
    ru.add_argument("--name", help='"Artist - Title" (Wrong, then this name)')
    ru.add_argument("--pick", help="the Discogs entry: r123 (release) or m123 (master)")
    ru.add_argument("--row", choices=["repeat", "after", "none", "discard", ""],
                    help="same as the record before / after, or not a record")
    ru.add_argument("--pressing", help="a release id, or held")
    ru.add_argument("--note", help="shown on the card")
    ru.set_defaults(fn=cmd_rule)
    gd = sub.add_parser("guard", help="run a batch job guarded: memory ceiling, stopped "
                        "when the box runs low, one at a time (cg guard -- cmd ...)")
    gd.add_argument("cmd", nargs=argparse.REMAINDER)
    gd.add_argument("--parallel", action="store_true", help="do not wait for other guarded jobs")
    gd.add_argument("--resource", default="", help="what it mostly uses (gpu0, gpu1, cpu, "
                    "net): waits only for guarded jobs on the same resource")
    gd.set_defaults(fn=cmd_guard)
    uk = sub.add_parser("unknown", help="covers saved as unknown in the web app")
    uk_sub = uk.add_subparsers(dest="what", required=True)
    ux = uk_sub.add_parser("export", help="write them as images plus unknown.csv")
    ux.add_argument("--out", help="folder (default data/unknown)")
    ux.set_defaults(fn=cmd_unknown)
    ra = sub.add_parser("ratings", help="thumbs up / down given in the web app")
    ra_sub = ra.add_subparsers(dest="what", required=True)
    ex = ra_sub.add_parser("export", help="write them to data/ratings/ratings.jsonl and .csv")
    ex.add_argument("--out", help="path without extension (default data/ratings/ratings)")
    ex.add_argument("--stale", action="store_true",
                    help="include ratings of matches a re-run has since changed")
    ex.set_defaults(fn=cmd_ratings)

    de = sub.add_parser("deleted", help="visits and crates deleted in the web app; restore one")
    de.add_argument("--restore", metavar="ID", help="a visit or crate id to bring back")
    de.set_defaults(fn=cmd_deleted)

    ide = sub.add_parser("identify", help="name the crops of a `cg segment` run")
    ide.add_argument("run_dir")
    ide.add_argument("--out", help="default: RUN_DIR/predictions_ocr.json (_vlm with --vlm)")
    ide.add_argument("--db")
    ide.add_argument("--video", help="the run's video: lets [clearer] read other frames of a look")
    ide.add_argument("--vlm", action="store_true", help="ask the vision model about the rest")
    ide.add_argument("--claude", action="store_true",
                     help="ask the Claude API about crops still unnamed (budget in config.toml)")
    ide.add_argument("--model", help="override [vlm] model")
    ide.add_argument("--base-url", help="override [vlm] base_url")
    ide.set_defaults(fn=cmd_identify)

    lw = sub.add_parser("live-worker", help="name live stills for the web app (stdin/stdout)")
    lw.set_defaults(fn=cmd_live_worker)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
