"""JSON API for the iPhone app (live crates). Same sign-in as the pages: Cloudflare Access
online (a service token for the app), or the LAN / Tailscale listener at home.

  GET  /api/live/hello                    who, the open visit, the segmenter's settings
  POST /api/live/visits                   start a visit {name, lat, lon}
  POST /api/live/visits/{vid}/end
  POST /api/live/crates                   a new live crate {visit, kind}
  POST /api/live/crates/{id}/stills?seq=&t=&sharp=   one JPEG still (body), once per seq
  ... &alt=1   a second picture of that record, one the crate's "want" asked for; alt=2, 3...
               the next views, each when "want" names the record again ([live] second_most)
  POST /api/live/crates/{id}/end?seconds=&stills=   filming stopped; stills = how many in all
  GET  /api/live/crates/{id}              the crate's records so far
  GET  /api/live/crates/{id}/video        bytes of the full video received so far
  PUT  /api/live/crates/{id}/video?offset=&size=&name=   one piece of the full video
"""
from __future__ import annotations

import base64
import json
import re
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from crategoblin.web import market, untitled
from crategoblin.web.live import STATUS, Live
from crategoblin.web.store import fingerprint, sha256_of

VIDEO_SUFFIX = {".mov", ".mp4", ".m4v"}


def routes(app, *, cfg: dict, store, visits, places, flow, worker, live: Live, job_or_404,
           video_magic, version: str) -> None:
    web = cfg["web"]
    lcfg = cfg.get("live") or {}
    limit = int(web["max_upload_mb"]) * 1024 * 1024
    max_still = int(float(lcfg.get("still_max_mb", 6)) * 1024 * 1024)
    max_stills = int(lcfg.get("max_stills", 3000))
    max_piece = int(float(lcfg.get("video_piece_max_mb", 8192)) * 1024 * 1024)
    save_every = int(float(lcfg.get("video_save_mb", 4)) * 1024 * 1024)
    free_floor = float(lcfg.get("video_free_gb", 10)) * 1e9
    piece_gen: dict[str, int] = {}  # job -> number of its newest piece request

    async def capped_body(request: Request, cap: int) -> bytes:
        """The request body, refused (413) as soon as it passes `cap` bytes."""
        try:
            if int(request.headers.get("content-length") or 0) > cap:
                raise HTTPException(413, "too large")
        except ValueError:
            raise HTTPException(400, "bad Content-Length") from None
        out = bytearray()
        async for chunk in request.stream():
            out += chunk
            if len(out) > cap:
                raise HTTPException(413, "too large")
        return bytes(out)

    def mine_visit(request: Request, vid: str):
        v = visits.get(vid) if re.fullmatch(r"[0-9a-f]{12}", vid or "") else None
        if not v or v.owner != request.state.user:
            raise HTTPException(404, "no such visit")
        return v

    async def body_json(request: Request) -> dict:
        try:
            data = json.loads((await request.body())[:4000] or b"{}")
        except ValueError:
            raise HTTPException(400, "JSON body expected") from None
        return data if isinstance(data, dict) else {}

    def visit_json(v) -> dict | None:
        if not v:
            return None
        from crategoblin.web.flow import visit_name

        return {"id": v.id, "name": visit_name(v), "named": bool(v.name),
                "started": v.started, "crates": len(visits.crates(v.id)),
                "finds": flow.count_finds(flow.visit_sure(v))}

    def crate_job(request: Request, job_id: str):
        job = job_or_404(job_id, request)
        if not live.dir(job.id).is_dir():
            raise HTTPException(404, "not a live crate")
        return job

    @app.get("/api/live/hello")
    def hello(request: Request):
        v = visits.open(request.state.user, flow.hours)
        vid = cfg["video"]
        return {"user": request.state.user, "version": version, "visit": visit_json(v),
                "segment": {k: vid[k] for k in ("analysis_fps", "analysis_width",
                                                "still_threshold", "merge_threshold",
                                                "min_segment_seconds", "best_frame_trim")},
                "still": {"long_side": int(lcfg.get("still_px", 1024)),
                          "quality": float(lcfg.get("still_quality", 0.85))},
                "video_chunk_mb": int(lcfg.get("video_chunk_mb", 16)),
                # over Cloudflare a request may carry 100 MB at most
                "video_piece_max_mb": min(int(max_piece // (1024 * 1024)),
                                          90 if request.state.via_access else 1 << 20),
                "tiers": cfg.get("tiers", {}), "alert_tier": flow.min_tier,
                # views of one record the phone keeps and may send (alt=1..spares)
                "spares": live.spares.most}

    @app.post("/api/live/visits")
    async def start_visit(request: Request):
        f = await body_json(request)

        def num(x):
            try:
                return float(x)
            except (TypeError, ValueError):
                return None

        lat, lon = num(f.get("lat")), num(f.get("lon"))
        if lat is None or lon is None:
            lat = lon = None
        v = visits.start(request.state.user, str(f.get("name") or "").strip(), lat, lon)
        if not v.name and lat is not None and places.on:
            def look():
                found = places.near(lat, lon)
                if found:
                    visits.place(v.id, found[0]["name"], lat, lon)
            threading.Thread(target=look, daemon=True, name="cg-place").start()
        return visit_json(v)

    @app.post("/api/live/visits/{vid}/end")
    def end_visit(request: Request, vid: str):
        visits.end(mine_visit(request, vid).id)
        return {"ok": True}

    @app.post("/api/live/crates")
    async def new_crate(request: Request):
        f = await body_json(request)
        job = live.create(request.state.user, "45" if str(f.get("kind")) == "45" else "lp")
        flow.filed(job, str(f.get("visit") or ""))
        where = visits.crate_of(job)
        return {"id": job.id, "kind": job.kind, "n": where[1].n if where else None,
                "visit": where[0].id if where else None}

    @app.post("/api/live/crates/{job_id}/stills")
    async def still(request: Request, job_id: str, seq: int, t: float, sharp: float = 0.0,
                    alt: int = 0):
        job = crate_job(request, job_id)
        if not 0 <= seq < 100000 or not 0 <= t < 24 * 3600:
            raise HTTPException(400, "seq or t out of range")
        body = await capped_body(request, max_still)
        if body[:3] != b"\xff\xd8\xff":
            raise HTTPException(415, "JPEG expected")
        if alt:  # taken whether it is still needed or not: the phone sends each once
            if not 1 <= alt <= live.spares.most:
                raise HTTPException(400, "alt out of range")
            if len(live.spares.all(job.id)) >= max_stills:
                raise HTTPException(413, "too many stills in one crate")
            return {"ok": True, "new": live.spares.add(job, seq, t, sharp, body, alt)}
        text: list[str] = []
        raw = request.headers.get("X-CG-Text", "")
        if raw:
            try:
                got = json.loads(base64.urlsafe_b64decode(raw[:12000] + "==="))
                text = [str(x)[:200] for x in got][:40] if isinstance(got, list) else []
            except ValueError:
                text = []
        if job.status != STATUS:
            known = any(s["seq"] == seq for s in live._stills(job.id))
            if known:
                return {"ok": True, "new": False}
            raise HTTPException(409, "crate is closed")
        received, _ = live.counts(job.id)
        if received >= max_stills:
            raise HTTPException(413, "too many stills in one crate")
        new = live.add_still(job, seq, t, sharp, body, text)
        received, waiting = live.counts(job.id)
        return {"ok": True, "new": new, "received": received, "waiting": waiting}

    @app.post("/api/live/crates/{job_id}/end")
    def end_crate(request: Request, job_id: str, seconds: float | None = None,
                  stills: int | None = None):
        job = crate_job(request, job_id)
        live.end(job, seconds, stills)
        return {"ok": True}

    @app.get("/api/live/crates/{job_id}")
    def crate(request: Request, job_id: str):
        job = crate_job(request, job_id)
        early = live.named(job.id) if job.status == STATUS else []  # before the ranked list
        recs = market.annotate(flow.ranked(job), flow.thin_listings, flow.few_owners)
        received, waiting = live.counts(job.id)
        from crategoblin.web.flow import badge, is_find

        # finds lead and are never cut off: one may be listed cheap (a pressing to check at
        # $2.55 fell off the 60 dearest of a 100-record crate)
        recs = sorted(recs, key=lambda r: not is_find(r, flow.min_tier))
        # named, the price still on its way: on top, never a find or an alert yet
        yours = flow.yours(job.owner)  # "You own this", "" when not
        seqs = {s["crop"]: s["seq"] for s in live._stills(job.id)}

        def seq(r: dict) -> dict:
            n = seqs.get(r.get("crop"), seqs.get(r.get("alt_crop")))
            return {} if n is None else {"seq": n}
        rows = [{**seq(r), "t": r["t"], "artist": r["artist"], "title": r["title"], "value": None,
                 "money": "…", "tier": None, "badge": "", "check": True, "find": False,
                 "thin": False, "thumb": f"/jobs/{job.id}/thumb/{r['crop']}",
                 "url": f"/jobs/{job.id}/results?open={r['kind']}-{r['id']}"} for r in early]
        for r in recs[: int(lcfg.get("list_max", 60))]:
            rows.append({**seq(r), **({"checking": True} if r.get("provisional") == "look" else {}),
                         "t": r.get("t"), "artist": r.get("artist"), "title": r.get("title"),
                         "value": None if r.get("provisional") == "look" else r.get("value"),
                         "money": market.quick(r),
                         "tier": None if r.get("provisional") else r.get("tier"),
                         "badge": "" if r.get("provisional") else badge(r),
                         "check": bool(r.get("check")),
                         "find": is_find(r, flow.min_tier), "thin": bool(r.get("thin")),
                         "store": r.get("store_price"), "own": yours.note(r),
                         "thumb": f"/jobs/{job.id}/thumb/{r['crop']}" if r.get("crop") else "",
                         "url": f"/jobs/{job.id}/results?open={r.get('kind')}-{r.get('id')}"})
        first = flow.first_still(job)
        return {"id": job.id, "status": job.status, "received": received, "waiting": waiting,
                # the crate's first picture, whole: small for a list, large for a tap ("": none)
                "first_still": first, "first_still_big": f"{first}?big=1" if first else "",
                "ended": live.ended(job.id), "records": rows,
                # records a second picture could help: the phone sends its spare with alt=1
                **({"want": want} if (want := live.spares.want(job) if job.status == STATUS
                                      else []) else {}),
                # closed: the covers that never showed a title, to look at again in the bin
                **({"untitled": {"line": untitled.line(len(blank)), "covers": [
                    {**seq(r), "t": r["t"], "artist": r.get("artist") or "",
                     "thumb": f"/jobs/{job.id}/thumb/{r['crop']}" if r.get("crop") else "",
                     "url": f"/jobs/{job.id}/results?open={r.get('kind')}-{r.get('id')}"}
                    for r in blank]}} if (blank := flow.untitled(job)) else {}),
                # failed naming batches (each is retried) and stills given up: never silent
                "failed": live.failures(job.id),
                "video": {"received": job.received if job.rerun == "upload" or
                          store.video(job).exists() else 0, "size": job.size},
                "url": f"/jobs/{job.id}/results"}

    # ---- the full video, in pieces (tus-like: the offset must match what is here) -----

    def room(more: int) -> None:
        """Refuse (507) when `more` bytes would leave the disk under [live] video_free_gb:
        what is here stays, and the phone tries again later."""
        import shutil

        if shutil.disk_usage(store.root).free - more < free_floor:
            raise HTTPException(507, "no room on the box")

    async def write_piece(request: Request, job, offset: int, size: int) -> int:
        """Write a piece to the video file as it arrives and return the new offset.

        Progress is saved every `video_save_mb`, and again if the phone's connection drops,
        so a long piece cut off half way keeps what arrived. A newer request for the same
        crate takes over: an older one still streaming stops writing."""
        import asyncio

        from starlette.requests import ClientDisconnect

        room(size - offset)
        gen = piece_gen[job.id] = piece_gen.get(job.id, 0) + 1
        got, saved = offset, offset
        head = b""

        def mine() -> None:
            if piece_gen.get(job.id) != gen:
                raise HTTPException(409, "a newer piece took over")

        def save(n: int) -> None:
            now = store.get(job.id)
            if piece_gen.get(job.id) == gen and now and not now.deleted_at and n != now.received:
                store.update(job.id, received=n)

        try:
            with store.video(job).open("r+b") as fh:
                fh.seek(offset)
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    mine()
                    if got + len(head) + len(chunk) - offset > max_piece:
                        raise HTTPException(413, "too large")
                    if got + len(head) + len(chunk) > size:
                        raise HTTPException(413, "more bytes than size")
                    if offset == 0 and got == 0 and len(head) + len(chunk) < 12:
                        head += chunk  # the first 12 bytes decide if this is a video
                        continue
                    if offset == 0 and got == 0:
                        chunk, head = head + chunk, b""
                        if not video_magic(chunk[:12]):
                            raise HTTPException(415, "not a video file")
                    fh.write(chunk)
                    got += len(chunk)
                    if got - saved >= save_every:
                        fh.flush()
                        save(got)
                        saved = got
                        room(0)
                if head:  # a whole piece under 12 bytes
                    if offset == 0 and not video_magic(head):
                        raise HTTPException(415, "not a video file")
                    fh.write(head)
                    got += len(head)
        except ClientDisconnect:
            save(got)
            print(f"live {job.id} video piece cut off at {got} of {size}", flush=True)
            raise HTTPException(400, "connection dropped") from None
        except asyncio.CancelledError:  # the app restarts: the phone goes on from here
            save(got)
            raise
        except OSError as e:
            print(f"live {job.id} video piece not written: {e.strerror}", flush=True)
            raise HTTPException(507, "no room on the box") from None
        mine()  # its last bytes may come after the newer one began: only that one completes
        save(got)
        return got

    @app.get("/api/live/crates/{job_id}/video")
    def video_offset(request: Request, job_id: str):
        job = crate_job(request, job_id)
        uploading = job.rerun == "upload"
        done = not uploading and store.video(job).exists() and job.size > 0
        return {"offset": job.received if (uploading or done) else 0, "size": job.size,
                "complete": done}

    @app.put("/api/live/crates/{job_id}/video")
    async def video_piece(request: Request, job_id: str, offset: int, size: int,
                          name: str = "crate.mov"):
        job = crate_job(request, job_id)
        suffix = Path(name).suffix.lower()
        if suffix not in VIDEO_SUFFIX:
            raise HTTPException(415, "not a video file")
        if not 0 < size <= limit:
            raise HTTPException(413, "video too large")
        if job.rerun != "upload":
            if store.video(job).exists() and job.size == size and job.received == size:
                return {"offset": size, "complete": True}  # already here
            if job.rerun or job.status not in (STATUS, "done"):
                raise HTTPException(409, "not now")
            store.update(job.id, name=f"crate{suffix}", size=size, received=0, rerun="upload")
            job = store.get(job.id)
            store.video(job).write_bytes(b"")
        if size != job.size:
            raise HTTPException(409, "size changed")
        if offset != job.received:
            return JSONResponse({"offset": job.received}, status_code=409)
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            raise HTTPException(400, "bad Content-Length") from None
        if declared > max_piece:
            raise HTTPException(413, "too large")
        if offset + declared > size:
            raise HTTPException(413, "more bytes than size")
        got = await write_piece(request, job, offset, size)
        if got < size:
            return {"offset": got, "complete": False}
        path = store.video(job)
        from starlette.concurrency import run_in_threadpool

        from crategoblin.video.decode import recorded

        fp = await run_in_threadpool(fingerprint, path, size, float(web.get("fingerprint_mb", 2)))
        sha = await run_in_threadpool(sha256_of, path)
        when, seconds = await run_in_threadpool(recorded, path)
        fresh = store.get(job.id)
        fields = {"received": got, "fingerprint": fp, "sha256": sha, "recorded": when,
                  "rerun": "full" if lcfg.get("auto_redo", True) else "", "error": ""}
        if seconds:
            fields["seconds"] = seconds
        if fresh.status == "done" and fields["rerun"]:
            fields["status"] = "queued"  # a live crate still naming stills queues on close
        store.update(job.id, **fields)
        live.poke()
        worker.poke()
        print(f"live {job.id} video complete: {size} bytes at {time.strftime('%H:%M:%S')}",
              flush=True)
        return {"offset": got, "complete": True}
