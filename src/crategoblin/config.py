"""Load config.toml, plus an optional overlay named by CG_CONFIG_OVERLAY.

The overlay is a small TOML file whose values replace config.toml's, table by table
(for example to point the answer caches at an empty folder for a cold timing run).
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config.toml"


def merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load(path: Path | None = None) -> dict:
    with open(path or DEFAULT_PATH, "rb") as f:
        cfg = tomllib.load(f)
    overlay = os.environ.get("CG_CONFIG_OVERLAY")
    if overlay and path is None:
        with open(overlay, "rb") as f:
            cfg = merge(cfg, tomllib.load(f))
    return for_kind(cfg, os.environ.get("CG_KIND", ""))


def for_kind(cfg: dict, kind: str) -> dict:
    """A 45s job ("45": a stack of 7-inch singles) reads [singles] over the tables above:
    each [singles.<table>] replaces those keys of <table>. Anything else is an LP job."""
    if kind != "45":
        return cfg
    over = {k: v for k, v in (cfg.get("singles") or {}).items() if isinstance(v, dict)}
    return {**merge(cfg, over), "kind": "45"}
