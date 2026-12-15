"""Fetch prices in the background while the covers are still being named.

Pricing is bounded by Discogs' 60 requests a minute, so it pays to start early: each
time a step of `cg identify` names records, their Discogs answers are fetched into the
shared cache by the calls `cg rank` makes first ([two_pass]). `cg rank` then reads them back
instead of waiting for them. The ranking does not change: only when the data arrives.
"""
from __future__ import annotations

import queue
import threading
from collections.abc import Callable

from crategoblin.price import rank
from crategoblin.price.discogs import Client


class Warmer:
    def __init__(self, client: Client, con=None, album_cfg: dict | None = None,
                 log: Callable[[str], None] = lambda s: None,
                 partial: Callable[[list[rank.Priced]], None] | None = None,
                 rank_cfg: dict | None = None, every: int = 10, first: int = 5):
        """With `partial` and `rank_cfg`, after `first` records and then every `every`,
        the ranking of those fetched so far is handed to `partial` (a first look while
        naming goes on)."""
        self.client, self.con, self.album_cfg, self.log = client, con, album_cfg, log
        self.partial, self.rank_cfg, self.every, self.first = partial, rank_cfg, every, first
        self._entries: dict[tuple[str, str], list[dict]] = {}
        self._lock = threading.Lock()
        self._fetched: set[tuple[str, str]] = set()
        self._q: queue.Queue[tuple[str, str] | None] = queue.Queue()
        self._seen: set[tuple[str, str]] = set()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="price-warmer", daemon=True)
        self.done = 0

    def start(self) -> Warmer:
        self._thread.start()
        return self

    def add(self, entries: list[dict]) -> None:
        """Queue the records these entries name, each once, in video order."""
        for e in sorted(entries, key=lambda e: float(e.get("t", 0))):
            k = rank._key(e)
            if k:
                with self._lock:
                    have = self._entries.setdefault(k, [])
                    if e not in have:
                        have.append(e)
            if k and k not in self._seen:
                self._seen.add(k)
                self._q.put(k)

    def _run(self) -> None:
        while not self._stop.is_set():
            k = self._q.get()
            if k is None:
                return
            p = rank.Priced(0.0, "", "", *k)
            two = (self.rank_cfg or {}).get("two_pass", {}).get("enabled")
            first = rank.rough_lookup if two else rank.lookup
            first(self.client, p, set(), self.con, self.album_cfg)
            self.done += 1
            self._fetched.add(k)
            if self.partial and self.rank_cfg and (
                    self.done == self.first or self.done % self.every == 0):
                self._first_look()

    def _first_look(self) -> None:
        """Rank what is fetched so far, from the cache alone (no new requests)."""
        try:
            with self._lock:
                preds = [dict(e) for k in sorted(self._fetched)
                         for e in self._entries.get(k, [])]
            self.partial(rank.price_run(self.client, preds, self.rank_cfg, set(),
                                        con=self.con, refine=False))
        except Exception as e:  # noqa: BLE001 - a first look must never stop the run
            self.log(f"first look skipped: {e}")

    def halt(self) -> None:
        """Take no more records, without waiting for the one being fetched."""
        self._stop.set()
        self._q.put(None)

    def stop(self, drain: bool = False) -> None:
        """Stop after the request in flight (or, with drain, once the queue is done);
        what is fetched stays in the cache."""
        if not drain:
            self._stop.set()
        self._q.put(None)
        self._thread.join(timeout=None if drain else 30)
        self.log(f"prices fetched early: {self.done} records, "
                 f"{self.client.requests} Discogs requests")
