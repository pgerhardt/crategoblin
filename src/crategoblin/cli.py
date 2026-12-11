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
