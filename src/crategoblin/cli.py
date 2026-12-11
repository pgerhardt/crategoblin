"""cg: crategoblin command line."""

from __future__ import annotations

import argparse
import json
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
    from PIL import Image

    from crategoblin.video import decode, segment

    cfg = config.load()["video"]
    video, out = Path(args.video), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ts, sigs, sharp = segment.analyse(
        decode.frames(video, fps=cfg["analysis_fps"], width=cfg["analysis_width"]))
    segs = segment.segments(ts, sigs, sharp, cfg["still_threshold"], cfg["merge_threshold"],
                            cfg["min_segment_seconds"])
    preds = []
    for i, s in enumerate(segs):
        entry = {"t": round(s.t_best, 2), "t_start": round(s.t_start, 2),
                 "t_end": round(s.t_end, 2), "sharpness": round(s.sharpness, 1)}
        if not args.no_crops:
            name = f"crop_{i:04d}_{s.t_best:06.1f}s.jpg"
            Image.fromarray(decode.frame_at(video, s.t_best)).save(out / name, quality=92)
            entry["crop"] = name
        preds.append(entry)
    (out / "predictions.json").write_text(json.dumps(preds, indent=1))
    print(f"{len(segs)} segments -> {out / 'predictions.json'}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    cfg = config.load()["eval"]
    truth = evalscore.load_truth(Path(args.truth))
    preds = evalscore.load_predictions(Path(args.predictions)) if args.predictions else []
    s = evalscore.score(truth, preds, cfg["time_slack_seconds"], cfg["fuzzy_match_threshold"])
    print(json.dumps(s.summary(), indent=2))
    if args.name:
        board = Path(args.scoreboard)
        if not board.exists():
            board.write_text(evalscore.SCOREBOARD_HEADER)
        when = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
        with open(board, "a") as f:
            f.write(evalscore.scoreboard_line(args.name, s, when, args.note) + "\n")
        print(f"logged to {board}")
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

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
