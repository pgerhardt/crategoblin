"""crategoblin web app: upload a crate video from the phone, watch it run, read the list.

Server-rendered pages, a few lines of plain JavaScript, no build step. Uploads use the
tus 1.0 resumable protocol (create, then PATCH chunks, HEAD to resume), so a long video
survives a flaky connection and stays under per-request size limits.
"""
from __future__ import annotations

import ipaddress
import json
import re
import threading
import time
from contextlib import asynccontextmanager
from datetime import UTC
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from crategoblin.identify import added, dividers, labelcheck, onlabel, storenote
from crategoblin.price import art, gems, guide, keeper
from crategoblin.price import wanted as most_wanted
from crategoblin.web import copyfact, market, place, review, untitled, upside, verdicts
from crategoblin.web.fixes import Fixes
from crategoblin.web.flow import Flow
from crategoblin.web.flow import badge as badge_of
from crategoblin.web.places import Places
from crategoblin.web.push import Push
from crategoblin.web.store import Store, fingerprint, sha256_of
from crategoblin.web.visits import Visits
from crategoblin.web.worker import Runner, Worker

HERE = Path(__file__).parent
TUS = {"Tus-Resumable": "1.0.0"}
VIDEO_TYPES = {".mov", ".mp4", ".m4v", ".hevc", ".mkv", ".webm"}
SAFE_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.jpe?g$")


def _metadata(header: str) -> dict[str, str]:
    """tus Upload-Metadata: comma-separated 'key base64value' pairs."""
    import base64

    out = {}
    for part in filter(None, (p.strip() for p in header.split(","))):
        key, _, val = part.partition(" ")
        try:
            out[key] = base64.b64decode(val).decode("utf-8", "replace") if val else ""
        except ValueError:
            out[key] = ""
    return out


def money(v: float | None) -> str:
    from crategoblin.price.rank import money as fmt

    return fmt(v)


def cover_thumb(src: Path, dst: Path, px: int) -> None:
    """A square thumbnail of the front cover: the segmenter's cover band, centre-cropped."""
    from PIL import Image

    from crategoblin.video.segment import BAND

    im = Image.open(src).convert("RGB")
    w, h = im.size
    top, bottom, left, right = BAND
    box = [left * w, top * h, right * w, bottom * h]
    side = min(box[2] - box[0], box[3] - box[1])
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    im = im.crop((int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2)))
    im = im.resize((px, px), Image.LANCZOS)
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, quality=82)


def title_of(job) -> str:
    """'Dec 11, 11:54 am' when the video says when it was filmed, else its file name."""
    if not job.recorded:
        return job.name
    from datetime import datetime

    d = datetime.fromtimestamp(job.recorded, UTC)  # wall time where filmed
    return f"{d:%b} {d.day}, {d.hour % 12 or 12}:{d:%M} {'am' if d.hour < 12 else 'pm'}"


def listed_as(job) -> str:
    """The Recent list: the camera's file name and when it was filmed ('IMG_5962 · 10:36 am'),
    so a video can be found in the camera roll."""
    stem = Path(job.name).stem + (" · 45s" if getattr(job, "kind", "lp") == "45" else "")
    if not job.recorded:
        return stem
    return f"{stem} · {title_of(job)}"


def priced_common(r: dict) -> bool:
    """Priced as a common copy: the pressing was not known (a thumbs-down here may be a
    dearer pressing missed; see `cg ratings export`)."""
    return r.get("kind") == "master" and not r.get("pressing") and \
        "most-owned" in (r.get("source") or "")


rkey = verdicts.rkey


def _version() -> str:
    """The code's git commit, kept with each rating."""
    import subprocess

    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HERE, check=False,
                              capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


VERSION = _version()


def day(ts: float | None) -> str:
    """'Dec 11': a day on this box's clock."""
    return time.strftime("%b %-d", time.localtime(ts)) if ts else ""


def mmss(t: float) -> str:
    m, s = divmod(int(t), 60)
    return f"{m}:{s:02d}"


def discogs_url(r: dict, job=None) -> str:
    """Where a record's Discogs link goes: its pressing's marketplace page when the pressing
    is known (the owner's correction, a release match, or a pressing the video named);
    otherwise the album's marketplace, narrowed to the crate's format."""
    from crategoblin.web import links

    return links.for_sale(r, job)


def in_crate(t: float, seconds: float | None) -> str:
    """Where a record sits in its crate, from when it showed in the clip (flipping front
    to back at an even pace): "near the front", "about 1/3 in", ... ; "" if unknown."""
    if not seconds or seconds <= 0 or t is None:
        return ""
    f = max(0.0, min(1.0, float(t) / float(seconds)))
    return ("near the front of the crate" if f < 0.15 else
            "about 1/4 of the way in" if f < 0.3 else "about 1/3 of the way in" if f < 0.42
            else "halfway in" if f < 0.58 else "about 2/3 of the way in" if f < 0.72 else
            "about 3/4 of the way in" if f < 0.87 else "near the back of the crate")


def video_magic(head: bytes) -> bool:
    """Whether a file starts like a phone video: MP4/MOV ('ftyp' box) or Matroska/WebM."""
    return (len(head) >= 12 and head[4:8] in (b"ftyp", b"wide", b"mdat", b"moov", b"free")
            or head[:4] == b"\x1aE\xdf\xa3")


def create_app(cfg: dict, root: Path, runner: Runner, start_worker: bool = True,
               access=None, places_fetch=None, push_send=None,
               live_runner=None, discogs_link=None, foryou_src=None,
               preview_fetch=None, fixes_src=None,
               stories_src=None) -> FastAPI:
    """`access` verifies Cloudflare Access tokens; built from [web] when require_access is
    true and none is given (tests pass one with a fake key server)."""
    web = cfg["web"]
    store = Store(root / web["data_dir"])
    visits = Visits(store, float(web.get("min_clip_seconds", 5)))
    from crategoblin.web.accounts import Accounts

    accounts = Accounts(store)  # one per Access identity; adds rows for existing owners
    places = Places(cfg.get("places") or {}, fetch=places_fetch)
    push = Push(store, cfg.get("push") or {}, send=push_send)
    from crategoblin.web import live as live_mod

    lcfg, pricers = cfg.get("live") or {}, None
    if not live_runner:
        n = int(lcfg.get("pricers", 0))
        pricers = [live_mod.Resident(cfg, do="price") for _ in range(n)]
        live_runner = [live_mod.Resident(cfg, do="name" if n else "")
                       for _ in range(max(1, int(lcfg.get("workers", 1))))]
    live = live_mod.Live(cfg, store, live_runner, pricers=pricers, on_find=lambda job, recs: live_found(job, recs),
                         on_end=lambda job: crate_done(job) if job.status == "done" else None,
                         after=live_mod.extras(store) if start_worker else None)
    worker = Worker(store, runner, on_done=lambda job: crate_done(job), hold=live.busy)
    if access is None and web.get("require_access"):
        from crategoblin.web.access import Access

        access = Access(web["access_team_domain"], web["access_aud"],
                        web.get("access_certs_minutes", 60),
                        services=web.get("access_service_owners") or {})
    import threading as _threading

    stopping = _threading.Event()

    @asynccontextmanager
    async def lifespan(_app):
        if start_worker:
            import threading

            threading.Thread(target=store.backfill_hashes, args=(fp_mb,), daemon=True,
                             name="cg-backfill").start()
            worker.start()
            live.start()
            from crategoblin.web.stories import warm

            threading.Thread(target=warm, args=(stories, store, stopping), daemon=True,
                             name="cg-stories").start()
        yield
        stopping.set()
        worker.stop()
        live.stop()

    app = FastAPI(title="crategoblin", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.store, app.state.worker, app.state.live = store, worker, live
    app.state.accounts = accounts
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    pages = Jinja2Templates(directory=HERE / "templates")
    pages.env.filters["money"] = money
    pages.env.filters["mmss"] = mmss
    pages.env.filters["stars"] = lambda r: keeper.stars(r.get("rating") or 0, r.get("votes") or 0)
    pages.env.filters["in_crate"] = in_crate
    pages.env.globals["discogs_url"] = discogs_url
    from crategoblin.web import links
    pages.env.globals.update(link_page=links.page, link_price=links.price, link_editions=links.editions)
    # the sheet's Music line: the Essentials reason without what the line already says
    pages.env.tests["ne_rating_want"] = lambda p: not (p.startswith("★") or p.endswith(" want"))
    pages.env.filters["title"] = title_of
    pages.env.filters["listed"] = listed_as
    pages.env.filters["day"] = day
    pages.env.filters["price"] = market.price_html
    pages.env.filters["price_long"] = market.long
    pages.env.filters["untitled_line"] = untitled.line
    pages.env.filters["store_money"] = storenote.money
    pages.env.globals["sticker_of"] = lambda job, r: storenote.sticker(
        r, storenote.load(store.run_dir(job.id))) if web.get("sticker_picture") else ""
    pages.env.filters["store_line"] = storenote.line
    pages.env.filters["headline"] = upside.headline_html
    thin_n = int((cfg.get("price_trust") or {}).get("thin_listings", 1))
    # the stylesheet and scripts go inside each page: one request per page, and nothing
    # for a proxy, cache or sign-in gate in front of /static to get wrong
    from markupsafe import Markup

    assets = {f.name: Markup(f.read_text().replace("</", "<\\/"))
              for f in (HERE / "static").iterdir() if f.suffix in (".css", ".js")}
    pages.env.globals["inline"] = assets.__getitem__
    from crategoblin.price.suggest import lines as suggest_lines
    from crategoblin.web.unread import Unread
    from crategoblin.web.words import W

    unread = Unread(web)
    pages.env.filters["suggest_lines"] = suggest_lines
    pages.env.filters["edition_price"] = upside.edition_price
    pages.env.globals["pressing_choices"] = upside.choices
    pages.env.globals["pressing_options"] = upside.options
    pages.env.globals["unread"] = unread
    pages.env.globals["w"] = W  # one name per thing (words.W)
    pages.env.globals["nav_home"] = lambda: flow.home  # [web] home: which tab is first
    labels_on = bool(((cfg.get("singles") or {}).get("label_check") or {}).get("enabled"))
    limit = int(web["max_upload_mb"]) * 1024 * 1024
    fp_mb = float(web.get("fingerprint_mb", 2))
    stale_days = float((cfg.get("discogs") or {}).get("cache_days", 7))

    known: set[str] = set()  # people already noted in this process
    lan = lan_listeners(web)
    lan_allow = [ipaddress.ip_network(n) for n in web.get("lan_allow", [])]
    lan_proxies = set(web.get("lan_trusted_proxies", []))

    @app.middleware("http")
    async def refused_answers(request: Request, call_next):
        """An answer the app did not take leaves a line in the log (never who or what)."""
        got = await call_next(request)
        if request.method == "POST" and got.status_code >= 400 and \
                request.url.path.endswith(("/mark", "/rate")):
            print(f"answer: REFUSED {got.status_code} {request.url.path}", flush=True)
        return got

    @app.middleware("http")
    async def who(request: Request, call_next):
        """Online, only requests signed by Cloudflare Access get through; the email in
        the token owns the jobs. Locally (require_access = false) everyone is ''.

        A request that came in on a LAN listener ([web] lan_listen) is decided by where it
        came from instead: a private or VPN address only, and it acts as the box's one
        signed-in person. Which listener is the socket's own address, never a header."""
        request.state.user, request.state.via_access = "", False
        server = request.scope.get("server") or ("", 0)
        if (str(server[0]), int(server[1] or 0)) in lan:
            from starlette.responses import PlainTextResponse

            ip = client_ip(request.client.host if request.client else "",
                           request.headers.get("x-forwarded-for", ""), lan_proxies)
            if not allowed(ip, lan_allow):
                request.state.refusal = "source not private"
                return PlainTextResponse("forbidden", status_code=403)
            # no identity on the home network / VPN: the box's LAN user (accounts.py)
            request.state.user = accounts.lan_user() or store.sole_person()
            if not request.state.user and access is not None:
                request.state.refusal = "no person on the box yet"
                return PlainTextResponse("sign in online once first", status_code=403)
            return await call_next(request)
        if access is not None:
            from starlette.concurrency import run_in_threadpool
            from starlette.responses import PlainTextResponse

            from crategoblin.web.access import HEADER, AccessError

            try:
                request.state.user = await run_in_threadpool(
                    access.verify, request.headers.get(HEADER))
            except AccessError:
                request.state.refusal = "no valid access token"
                return PlainTextResponse("forbidden", status_code=403)
            request.state.via_access = True
            if request.state.user not in known:
                known.add(request.state.user)
                store.seen(request.state.user)
                accounts.signed_in(request.state.user)
                if web.get("adopt_ownerless"):
                    n = store.adopt_ownerless(request.state.user)
                    if n:
                        print(f"adopted {n} jobs from before sign-in", flush=True)
        return await call_next(request)

    @app.middleware("http")
    async def live_log(request: Request, call_next):
        """One journal line per /api/live request (the phone app's API): method, path,
        status, bytes in and out, milliseconds, where from (loopback / tailscale / lan /
        online) and, for a refusal, why. Never a person, token, header or address."""
        if not request.url.path.startswith("/api/live"):
            return await call_next(request)
        t0 = time.monotonic()
        try:
            resp = await call_next(request)
        except Exception:
            print(f"live api: {request.method} {request.url.path} 500 "
                  f"{(time.monotonic() - t0) * 1000:.0f}ms {source_class(request)} "
                  "error=exception", flush=True)
            raise
        why = getattr(request.state, "refusal", "")
        if resp.status_code >= 400 and not why:
            body = b""
            async for chunk in resp.body_iterator:
                body += chunk if isinstance(chunk, bytes) else chunk.encode()
            why = refusal_class(body[:400])
            from starlette.responses import Response as _Resp
            resp = _Resp(body, status_code=resp.status_code, headers=dict(resp.headers))
        print(f"live api: {request.method} {request.url.path} {resp.status_code} "
              f"in={request.headers.get('content-length') or 0} "
              f"out={resp.headers.get('content-length') or '-'} "
              f"{(time.monotonic() - t0) * 1000:.0f}ms {source_class(request)}"
              + (f" refused={why}" if why else ""), flush=True)
        return resp

    def dated(job):
        """Jobs from before filming dates were kept get theirs on first view."""
        if job.status == "done" and job.seconds is None:
            from crategoblin.video.decode import recorded

            video = store.video(job)
            if video.exists():
                job.recorded, job.seconds = recorded(video)
                store.update(job.id, recorded=job.recorded, seconds=job.seconds)
        return job

    def job_or_404(job_id: str, request: Request):
        """The job, if it is this person's; anyone else's is 'no such job'."""
        job = store.get(job_id) if re.fullmatch(r"[0-9a-f]{12}", job_id) else None
        if not job or job.owner != request.state.user or job.deleted_at:
            raise HTTPException(404, "no such job")
        return dated(job)

    # ---- pages ----------------------------------------------------------------------

    flow = Flow(cfg, store, visits, places, push, pages, job_or_404, worker)
    app.state.flow = flow
    fixes = fixes_src or Fixes(cfg, root)  # the owner's corrections, shown at read time
    flow.fixes = fixes
    from crategoblin.web.discogs_link import Link

    flow.accounts, flow.discogs = accounts, discogs_link or Link()
    from crategoblin.web.misprint import Misprints
    flow.misprints = Misprints(root / (cfg.get("catalog") or {}).get(
        "details_db", "data/discogs/release-details.db"), cfg.get("misprints") or {},
        cached=getattr(fixes, "cached", None))
    from crategoblin.web.unknown import Unknowns

    flow.unknowns = Unknowns(store)
    from crategoblin.web.favorites import Favorites

    favorites = flow.favorites = Favorites(store)  # the player's hearts (taste, per person)
    from crategoblin.web.stories import Stories

    stories = app.state.stories = stories_src or Stories(
        cfg, root, client=fixes.client if "stories" in cfg else None)
    if "stories" not in cfg:
        stories.on = False  # no [stories] section (tests): never reach Wikipedia  # Milestone 11: covers the app could not name
    flow.story_dir = root / (cfg.get("stories") or {}).get("cache_dir", "data/stories")
    flow.keys_dir = root / "eval" / "truth"  # answer keys: their unsure rows join Review
    _segs: dict[str, tuple[float, dict]] = {}

    def step_range(job, crop: str) -> dict | None:
        """Where the frame stepper may go for a record: its segment, step_margin_seconds
        either side; None without the video (deleted) or the segment."""
        if not crop or not store.video(job).exists():
            return None
        f = store.run_dir(job.id) / "predictions.json"
        if not f.exists():
            return None
        m = f.stat().st_mtime
        got = _segs.get(job.id)
        if got is None or got[0] != m:
            got = (m, {s["crop"]: s for s in json.loads(f.read_text()) if s.get("crop")})
            _segs[job.id] = got
        seg = got[1].get(crop)
        if seg is None:
            return None
        margin = float(web.get("step_margin_seconds", 1.0))
        return {"t": float(seg["t"]), "step": float(web.get("step_seconds", 0.25)),
                "lo": max(float(seg.get("t_start", seg["t"])) - margin, 0.0),
                "hi": float(seg.get("t_end", seg["t"])) + margin}

    pages.env.globals["step_range"] = step_range
    pages.env.globals["version"] = VERSION
    pages.env.globals["review_waiting"] = lambda request: flow.waiting(
        getattr(request.state, "user", "") or "")
    flow.shiny.db = root / flow.shiny.db
    flow.shiny.catalog = root / (cfg.get("catalog") or {}).get("db_path", "none")
    from crategoblin.web.stores import Masters

    flow.masters = Masters(flow.shiny.catalog)  # release -> album, to match repeat visits
    from crategoblin.web.by_artist import Names

    adb = (cfg.get("catalog") or {}).get("artists_db")
    flow.artists = Names(root / adb if adb else None)  # whose other names an artist has
    from crategoblin.web.foryou import ForYou

    flow.foryou = foryou_src or ForYou(cfg, root, lambda: accounts.lan_user() or
                                       store.sole_person())
    crate_done = flow.crate_done
    live_found = flow.live_found
    flow.routes(app)
    from crategoblin.web import live_api

    live_api.routes(app, cfg=cfg, store=store, visits=visits, places=places, flow=flow,
                    worker=worker, live=live, job_or_404=job_or_404, video_magic=video_magic,
                    version=VERSION)

    @app.get("/upload", response_class=HTMLResponse)
    def home(request: Request):
        """The first page: one video at a time, no visit (still works)."""
        return pages.TemplateResponse(request, "index.html", {
            "jobs": [dated(j) for j in store.recent(request.state.user)], "chunk": int(web["chunk_mb"]) * 1024 * 1024,
            "first_still": flow.first_still,
            "fp_mb": fp_mb, "wait_s": float(web.get("upload_wait_seconds", 20))})

    def repeat_url(job) -> str:
        """Where a repeat of `job` (same person, same video) should land."""
        if job.status == "done":
            return f"/jobs/{job.id}/results?seen=1"
        return f"/jobs/{job.id}"

    @app.get("/lookup")
    def lookup(request: Request, fp: str = "", name: str = "", size: int = 0):
        """Before uploading: has this person already sent this video? The one check
        every upload path uses: by file name and exact size (no reading needed), or by
        fingerprint (catches a renamed copy). The server confirms by whole-file hash."""
        user = request.state.user
        job = (store.same_video(user, fingerprint=fp[:200]) if fp else
               store.same_video(user, name=Path(name).name[:120], size=size) if name else None)
        where = visits.crate_of(job) if job else None
        return JSONResponse({"url": repeat_url(job), "status": job.status, "job": job.id,
                             "visit": where[0].id if where else "",
                             # finished, and its video is here: it can be put in another visit
                             "again": job.status == "done" and not job.rerun
                             and store.video(job).exists(),
                             "what": flow.describe(job) or job.name} if job else {})

    @app.post("/jobs/{job_id}/again")
    async def send_again(request: Request, job_id: str):
        """The same video for another visit, without sending it again. The person was asked
        "Transfer previous matches?": transfer=1 takes over their verdicts, fixes, marks
        and added records from the first upload; transfer=0 starts clean. Nothing is
        carried unless they said yes."""
        import os
        import shutil
        from urllib.parse import parse_qs

        from crategoblin.identify import added, ruled

        first = job_or_404(job_id, request)
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()[:500]).items()}
        if form.get("transfer") not in ("0", "1"):
            raise HTTPException(400, "transfer 1 or 0")
        if first.status != "done" or first.rerun or not store.video(first).exists():
            raise HTTPException(409, "that video is not finished here")
        if store.active(request.state.user) >= int(web.get("max_active_jobs", 3)):
            raise HTTPException(429, "finish or wait for the videos already sent")
        job = store.create(first.name, first.size, request.state.user,
                           form.get("kind") or first.kind)
        try:
            os.link(store.video(first), store.video(job))  # one copy on disk, two crates
        except OSError:
            shutil.copy2(store.video(first), store.video(job))
        if form["transfer"] == "1":
            n = store.carry(first, job)
            run = store.run_dir(job.id)
            run.mkdir(parents=True, exist_ok=True)
            ruled.save(store.run_dir(first.id), run, store.ruled(first.id))
            mine = store.dir(first.id) / added.NAME
            if mine.exists():
                shutil.copy2(mine, store.dir(job.id) / added.NAME)
            log(f"upload {job.id} repeats {first.id}: {n} verdicts carried")
        else:
            log(f"upload {job.id} repeats {first.id}: starts clean")
        flow.filed(job, form.get("visit", ""))
        store.update(job.id, received=first.size, status="queued", recorded=first.recorded,
                     seconds=first.seconds, fingerprint=first.fingerprint, sha256=first.sha256)
        flow.uploaded(store.get(job.id))
        worker.poke()
        return JSONResponse({"job": job.id, "url": f"/jobs/{job.id}"}, status_code=201)

    @app.get("/jobs/{job_id}", response_class=HTMLResponse)
    def job_page(request: Request, job_id: str):
        job = job_or_404(job_id, request)
        if job.same_as:
            first = store.get(job.same_as)
            if first and first.owner == job.owner:
                return RedirectResponse(repeat_url(first), 303)
        if job.status == "short":  # too short to be a crate: back to its visit
            v = flow.visit_of(job)
            return RedirectResponse(f"/visits/{v.id}?all=1" if v else "/", 303)
        if job.status in ("done", "live") or (
                job.rerun and (store.run_dir(job_id) / "ranked.json").exists()):
            return RedirectResponse(f"/jobs/{job_id}/results", 303)
        return pages.TemplateResponse(request, "job.html", {
            "job": job, "poll": web["poll_seconds"]})

    @app.get("/jobs/{job_id}/progress", response_class=HTMLResponse)
    def progress(request: Request, job_id: str):
        job = job_or_404(job_id, request)
        best = []
        part = store.run_dir(job_id) / "ranked.partial.json"
        if job.status == "running" and not job.rerun and part.exists():
            try:
                best = [r for r in market.annotate(json.loads(part.read_text()), thin_n)
                        if not r.get("check")]
            except ValueError:
                best = []
        r = pages.TemplateResponse(request, "_progress.html", {
            "job": job, "best": best[: int(web.get("best_so_far", 5))],
            "compact": bool(job.rerun)})
        if job.status == "done":
            r.headers["X-Redirect"] = f"/jobs/{job_id}/results"
        return r

    from crategoblin.web.preview import Preview, spotify_url

    listen = Preview(cfg.get("preview"), root, fetch=preview_fetch)
    pages.env.filters["spotify"] = spotify_url
    if preview_fetch is None and not cfg.get("preview"):
        listen.on = False  # no [preview] section (tests): never reach Apple

    @app.get("/jobs/{job_id}/preview")
    def preview(request: Request, job_id: str, t: str = ""):
        """A record's 30-second preview, looked up when its details are opened."""
        job = job_or_404(job_id, request)
        r = shown(request, job, t)
        got = None
        if r.get("kind") != "read" and not r.get("wrong_only"):
            got = listen.find(r.get("artist") or "", r.get("title") or "", job.kind or "lp")
        fav = bool(got) and favorites.has(request.state.user, job.id, t)
        return JSONResponse({"found": bool(got), "fav": fav, **(got or {})},
                            headers={"Cache-Control": "no-store"})

    def shown(request: Request, job, t: str) -> dict:
        """One record of a job as its owner sees it (their fixes applied), or 404."""
        f = store.run_dir(job.id) / "ranked.json"
        recs = json.loads(f.read_text()) if f.exists() else []
        r = next((r for r in recs if rkey(r) == t), None)
        if r is None:
            raise HTTPException(404, "no such record")
        return flow.rule(request.state.user, job, fixes.apply(
            [r], store.reviewed(request.state.user, job.id), rkey, job.kind or "lp"))[0]

    @app.get("/jobs/{job_id}/story")
    def story(request: Request, job_id: str, t: str = ""):
        """A record's story, written the first time its details are opened (then cached
        per master), from Discogs and Wikipedia facts only."""
        job = job_or_404(job_id, request)
        r = shown(request, job, t)
        if r.get("renamed"):  # the owner renamed it: the story of their entry, or none
            r = ({"kind": "release", "id": r["fixed_release"], "artist": r.get("artist"),
                  "title": r.get("title")} if r.get("fixed_release") else {"check": True})
        if r.get("check") or not stories.on:
            return JSONResponse({"sentences": [], "plain": "", "sources": [],
                                 "checked": False})
        got = stories.request(r, kind45=job.kind == "45")
        pending = bool(got.get("pending"))
        return JSONResponse({k: got.get(k) or [] for k in ("sentences", "sources")}
                            | {"plain": got.get("plain") or "", "pending": pending,
                               "checked": bool(got.get("checked"))},
                            headers={"Cache-Control": "no-store" if pending
                                     else "private, max-age=600"})

    @app.post("/jobs/{job_id}/favorite")
    async def favorite(request: Request, job_id: str):
        """The player's heart: this song is a favorite of this person (on=1) or not (on=0)."""
        from urllib.parse import parse_qs

        job = job_or_404(job_id, request)
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()[:300]).items()}
        t, on = form.get("t", ""), form.get("on") == "1"
        r = shown(request, job, t)
        song = None
        if on:
            song = listen.find(r.get("artist") or "", r.get("title") or "", job.kind or "lp")
            if not song:
                raise HTTPException(409, "no preview to favorite")
        favorites.set(request.state.user, job.id, t, on, r, song)
        return JSONResponse({"fav": on})

    def crate_recs(request: Request, job, f):
        """A crate's records with everything its pages show: the person's verdicts and
        fixes, markets, Music, sets, history, For you, and where each one is in the clip."""
        recs = market.own_pressing(json.loads(f.read_text()))
        rated = store.ratings(request.state.user, job.id,
                              {rkey(r): (r["kind"], str(r["id"])) for r in recs})
        recs = art.merge(keeper.merge(gems.merge(verdicts.apply(recs, rated, rkey), f.parent),
                                      f.parent), f.parent)
        # the owner's fixes after the run's extras: a renamed record drops the wrong name's
        recs = market.annotate(flow.rule(request.state.user, job, fixes.apply(
            recs, store.reviewed(request.state.user, job.id), rkey, job.kind or "lp")), thin_n)
        upside.annotate(recs, flow.pcfg, flow.tiers, flow.min_tier)  # the pressing state
        guide.attach(f.parent, recs, flow.guide_on,  # its guided check: open, or on demand
                     guide.tells_for(root, request.state.user))
        labelcheck.annotate(f.parent, recs, job.kind == "45" and labels_on)
        dividers.annotate(f.parent, recs, flow.dividers_on)
        untitled.annotate(f.parent, recs, flow.nameless_on)
        onlabel.annotate(f.parent, recs)  # "On the label: sticker"
        copyfact.annotate(job.id, recs, copyfact.load(cfg, root), job.carried)  # "Loose disc: ..."
        flow.shiny.annotate(most_wanted.annotate(recs, cfg.get("most_wanted")))
        flow.notable(job, recs)  # Shiny, Misprint, Promo: on this copy, or possible
        flow.mark_sets(job, recs)  # one disc of a set: which of its discs the visit showed
        flow.mark_history(job, recs)  # a repeat visit: seen at this store before, or new
        if flow.foryou:  # For you: the person's own taste (owned records marked)
            flow.foryou.annotate(request.state.user, recs)
        if job.status == "done":  # its number from the front, and what is beside it
            place.annotate(recs, job.id, job.kind)
        # each record's neighbours in the crate (by time in the clip), to find it again
        order = sorted((r for r in recs if r.get("t") is not None), key=lambda r: r["t"])
        has_video = store.video(job).exists() and job.rerun != "upload"
        for i, r in enumerate(order):
            r["prev_rec"] = order[i - 1] if i else None
            r["next_rec"] = order[i + 1] if i + 1 < len(order) else None
            span = float(web.get("find_seconds", 1.5))
            end = float(job.seconds or r["t"] + span)
            r["find_ms"] = [int(1000 * max(0.0, min(end - 0.1, r["t"] + d)))
                            for d in (-span, 0.0, span)] if has_video else []
        return recs, rated

    @app.get("/jobs/{job_id}/results", response_class=HTMLResponse)
    def results(request: Request, job_id: str, open: str = "", seen: str = "",
                sort: str = ""):
        job = job_or_404(job_id, request)
        f = store.run_dir(job_id) / "ranked.json"
        if not f.exists():
            return RedirectResponse(f"/jobs/{job_id}", 303)
        recs, rated = crate_recs(request, job, f)
        sure = [r for r in recs if not r.get("check") and not r.get("check_pressing")]
        if sort == "listen":  # "Good listen" (early version): best rated first
            sure.sort(key=lambda r: -(r.get("good_listen") or 0))
        elif sort == "foryou":  # For you: Good listen lifted by the person's taste
            sure.sort(key=lambda r: -(r.get("for_you") if r.get("for_you") is not None
                                      else -9))
        elif sort == "wanted":  # Most wanted: many want it, few have it
            sure.sort(key=lambda r: -(r.get("mw_score") or 0))
        elif sort == "keeper":  # Keepers: worth owning for the music, whatever the price
            sure.sort(key=lambda r: -(r.get("keeper") if r.get("keeper") is not None else -9))
        sure.sort(key=lambda r: "divider" in r)  # a bin divider comes last
        pressing = [r for r in recs if r.get("check_pressing") and not r.get("check")]
        check = [r for r in recs if r.get("check")]
        # ?open=master-123 opens that record's details (a link to one record)
        priced = f.stat().st_mtime
        return pages.TemplateResponse(request, "results.html", {
            "job": job, "sure": sure, "pressing": pressing, "check": check, "open_id": open,
            "check_open": any(f"{r['kind']}-{r['id']}" == open for r in check),
            "unknown": flow.unknowns.saved(request.state.user, job.id), "first": flow.first_still(job), "rated": rated, "seen": bool(seen), "sort": sort, "where": visits.crate_of(job), "priced": priced, "poll": web["poll_seconds"], "compact": True,
            "stale": time.time() - priced > stale_days * 86400,
            "can_redo": job.status == "done" and store.video(job).exists()})

    @app.get("/jobs/{job_id}/sheet", response_class=HTMLResponse)
    def sheet(request: Request, job_id: str, t: str = ""):
        """One record's sheet (a partial the list pages show over themselves): decision
        first, then where to find it, demand, music, listen, and the rest under More."""
        job = job_or_404(job_id, request)
        f = store.run_dir(job_id) / "ranked.json"
        if not f.exists():
            raise HTTPException(404)
        recs, rated = crate_recs(request, job, f)
        r = next((r for r in recs if rkey(r) == t), None)
        if r is None:
            raise HTTPException(404, "no such record")
        fix = store.reviewed(request.state.user, job_id).get(t) or {}
        return pages.TemplateResponse(request, "_sheet.html", {
            "r": r, "job": job, "k": t, "v": rated.get(t, 0), "fix": fix,
            "maybe": {} if rated.get(t) or fix else review.isit(r, review.reads_by_crop(f.parent)),
            "added_by": added.who(f.parent, t),
            "where": visits.crate_of(job), "badge": badge_of(r),
            "gem_types": flow.gem_types,
            "unknown": flow.unknowns.saved(request.state.user, job.id),
            "missed": store.marks(request.state.user, job.id, "missed").get(t),
            "bought": flow.bought.all(request.state.user).get((job.id, t)),
            "usual": flow.bought.usual(request.state.user, flow.store_of(flow.visit_of(job)), job.kind),
            "most": flow.bought.most, "own": flow.yours(request.state.user).note(r)})

    @app.post("/jobs/{job_id}/mark")
    async def set_mark(request: Request, job_id: str):
        """The owner's marks on a record: which pressing it is ("pressing": an edition's
        release id, or "held": look at the record again), or a "missed value" flag with a note (cg cases
        export); an empty value clears the mark."""
        from urllib.parse import parse_qs

        job = job_or_404(job_id, request)
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()[:2000]).items()}
        name, value = form.get("name", ""), form.get("value", "")
        ok = {"pressing": ("up", "common", "held", ""), "missed": ("1", ""),
              "row": (*verdicts.ROW_GONE, "")}  # the same record as its neighbour, or no record to list
        if name not in ok or not (value in ok[name] or (name == "pressing" and value.isdigit()
                                                        and len(value) <= 12)):
            raise HTTPException(400, "pressing: an edition's release id, up, common, held or "
                                     "empty; missed: 1 or empty; row: repeat, after, discard, none or empty")
        f = store.run_dir(job_id) / "ranked.json"
        recs = json.loads(f.read_text()) if f.exists() else []
        r = next((r for r in recs if rkey(r) == form.get("rkey")), None)
        if r is None:
            raise HTTPException(404, "no such record")
        note = (form.get("note") or "").strip()[:300] or None
        store.mark(request.state.user, job.id, rkey(r), name, value or None, r, note)
        print(f"answer: {job.id} {rkey(r)} {name}={value or 'cleared'} saved", flush=True)
        flow._waiting.pop(request.state.user, None)  # the Review badge counts again
        back = form.get("back", "")
        if back.startswith("/review") and "//" not in back:  # a plain form (Review)
            return RedirectResponse(back, 303)
        return JSONResponse({"name": name, "value": value})

    @app.post("/jobs/{job_id}/tell")
    async def add_tell(request: Request, job_id: str):
        """The owner's own tell for an album's pressings (what they look at to tell them
        apart), kept per album for them and shown in its pressing guide."""
        from urllib.parse import parse_qs

        job = job_or_404(job_id, request)
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()[:2000]).items()}
        f = store.run_dir(job_id) / "ranked.json"
        recs = json.loads(f.read_text()) if f.exists() else []
        r = next((r for r in recs if rkey(r) == form.get("rkey")), None)
        pick = (store.reviewed(request.state.user, job.id).get(rkey(r) if r else "") or {}).get("pick") or ""
        album = pick[1:] if pick.startswith("m") and pick[1:].isdigit() else (
            str(r["id"]) if r and r.get("kind") == "master" else "")
        if r is None or not album:
            raise HTTPException(404, "no such album")
        text = (form.get("text") or "").strip()
        if not text:
            raise HTTPException(400, "text: what you look at")
        ts = guide.add_tell(root, request.state.user, album, text, time.time())
        print(f"answer: {job.id} {rkey(r)} tell saved", flush=True)
        return JSONResponse({"tells": [t["text"] for t in ts]})

    @app.get("/r/{job_id}/{key}")
    def record_link(request: Request, job_id: str, key: str, t: str = ""):
        """A link to one record (alerts, Best so far): its sheet over its visit, in Dig
        while that visit is open."""
        job = job_or_404(job_id, request)
        f = store.run_dir(job_id) / "ranked.json"
        recs = json.loads(f.read_text()) if f.exists() else []
        r = next((r for r in recs if rkey(r) == t), None) or next(
            (r for r in recs if f"{r.get('kind')}-{r.get('id')}" == key), None)
        if r is None:
            return RedirectResponse(f"/jobs/{job_id}/results", 303)
        where = visits.crate_of(job)
        live = visits.open(request.state.user, flow.hours)
        page = (f"/jobs/{job_id}/results" if not where else
                flow.dig_url if live and live.id == where[0].id else f"/visits/{where[0].id}")
        return RedirectResponse(f"{page}#rec={job_id}/{rkey(r)}", 303)

    @app.get("/jobs/{job_id}/review", response_class=HTMLResponse)
    def review_job(request: Request, job_id: str, only: str = "", at: str = ""):
        """Review one crate: a record per screen, with Correct / Incorrect / Hold."""
        job = job_or_404(job_id, request)
        f = store.run_dir(job_id) / "ranked.json"
        if not f.exists():
            return RedirectResponse(f"/jobs/{job_id}", 303)
        only = "unsure" if only == "unsure" else "all"
        crate = flow.rule(request.state.user, job, market.annotate(
            art.merge(json.loads(f.read_text()), f.parent), thin_n), drop=False)
        recs = review.pick(crate, only, at)
        where = visits.crate_of(job)
        return pages.TemplateResponse(request, "review.html", {
            "tab": "visits", "only": only, "at": at,
            "heading": ("Crate " + str(where[1].n)) if where else title_of(job),
            "back": f"/jobs/{job_id}/results", "base": f"/jobs/{job_id}/review",
            "cards": review.cards(job, store.run_dir(job_id), recs,
                                  store.reviewed(request.state.user, job_id), crate=crate)})

    @app.get("/jobs/{job_id}/labelimg/{name}")
    def label_img(request: Request, job_id: str, name: str):
        """A single's centre label cut out of its frame (identify.labelcrop)."""
        job_or_404(job_id, request)
        f = store.run_dir(job_id) / "labels" / name
        if not SAFE_NAME.fullmatch(name) or not f.exists():
            raise HTTPException(404)
        return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})

    @app.post("/jobs/{job_id}/rerun")
    async def rerun(request: Request, job_id: str):
        """Do a finished video again without uploading it again: 'full' (every stage) or
        'prices' (pricing only). The results shown stay until the new ones are ready.
        'as45' / 'aslp' correct the job's kind (a stack of singles sent as LPs, or the other
        way) and run every stage again; a job still waiting its turn just changes kind."""
        job = job_or_404(job_id, request)
        from urllib.parse import parse_qs  # a one-field form: no form library needed

        got = parse_qs((await request.body()).decode()[:400])
        what = got.get("what", ["full"])[0]
        from crategoblin.web.flow import back_to

        done = back_to(got.get("back", [""])[0], f"/jobs/{job_id}/results")
        if what not in ("full", "prices", "as45", "aslp"):
            raise HTTPException(400, "full, prices, as45 or aslp")
        kind = {"as45": "45", "aslp": "lp"}.get(what)
        if kind and job.status == "queued" and not job.rerun:
            store.update(job.id, kind=kind)
            return RedirectResponse(f"/jobs/{job_id}", 303)
        if kind:
            what = "full"
        if job.status != "done" or job.rerun or not store.video(job).exists():
            raise HTTPException(409, "not now")
        if store.active(request.state.user) >= int(web.get("max_active_jobs", 3)):
            raise HTTPException(429, "finish or wait for the videos already sent")
        store.update(job.id, status="queued", rerun=what, error="", stage="", detail="",
                     **({"kind": kind} if kind else {}))
        worker.poke()
        return RedirectResponse(done, 303)

    @app.get("/jobs/{job_id}/front/{name}")
    def front(request: Request, job_id: str, name: str, big: int = 0):
        """A record's whole frame, small (or large): the crate around it shows, which a
        cover thumbnail cuts away. Made once, from the picture already kept."""
        job_or_404(job_id, request)
        run = store.run_dir(job_id)
        if not SAFE_NAME.fullmatch(name) or not (run / name).exists():
            raise HTTPException(404)
        out = run / "front" / (("big-" if big else "") + name)
        if not out.exists():
            from PIL import Image

            px = int(web.get("front_big_px" if big else "front_px", 1000 if big else 216))
            im = Image.open(run / name).convert("RGB")
            im.thumbnail((px, px), Image.LANCZOS)
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(f".{threading.get_ident()}.tmp")
            im.save(tmp, "JPEG", quality=80)
            tmp.replace(out)
        return FileResponse(out, media_type="image/jpeg",
                            headers={"Cache-Control": "max-age=604800"})

    @app.get("/jobs/{job_id}/thumb/{name}")
    def thumb(request: Request, job_id: str, name: str):
        job_or_404(job_id, request)
        if not SAFE_NAME.fullmatch(name):
            raise HTTPException(404)
        src = store.run_dir(job_id) / name
        if not src.exists():
            raise HTTPException(404)
        straight = store.run_dir(job_id) / "covers" / name  # `cg covers`, when it found one
        if straight.exists():
            return FileResponse(straight, media_type="image/jpeg",
                                headers={"Cache-Control": "max-age=86400"})
        small = store.run_dir(job_id) / "covers" / "plain" / name
        if not small.exists():
            from crategoblin.identify.cover import picture_of

            other = store.run_dir(job_id) / picture_of(store.run_dir(job_id), name)
            cover_thumb(other if other.exists() else src, small, int(web["thumb_px"]))
        # not cached by the browser: a straightened one may replace it when the job ends
        return FileResponse(small, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

    @app.post("/jobs/{job_id}/rate")
    async def rate(request: Request, job_id: str):
        """Thumbs up (1), down (-1) or cleared (0) on one record, with what was shown."""
        from urllib.parse import parse_qs

        job = job_or_404(job_id, request)
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()[:1000]).items()}
        try:
            verdict = int(form.get("verdict", ""))
        except ValueError:
            raise HTTPException(400, "verdict 1, -1 or 0") from None
        if verdict not in (1, -1, 0, verdicts.HOLD):
            raise HTTPException(400, "verdict 1, -1, 2 or 0")
        f = store.run_dir(job_id) / "ranked.json"
        recs = json.loads(f.read_text()) if f.exists() else []
        r = next((r for r in recs if rkey(r) == form.get("rkey")), None)
        if r is None:
            raise HTTPException(404, "no such record")
        crop = r.get("crop") or ""
        # Fix match: the Discogs entry the owner picked ("r123" / "m123"), Wrong only
        pick = (form.get("pick") or "").strip().lower()
        pick = pick if verdict == -1 and re.fullmatch(r"[rm]\d{1,10}", pick) else None
        correction = (form.get("correction") or "").strip()[:200] or None
        if verdict == -1 and not pick and correction:
            from crategoblin.web.fixes import parse_ref
            ref = parse_ref(correction)  # a Discogs link saved as the name: that entry
            if ref:
                got = fixes.entry(ref[0] + ref[1], job.kind or "lp")
                if got:
                    pick = got["pick"]
                    correction = f"{got['artist']} - {got['title']}"
        store.rate(request.state.user, job.id, rkey(r), verdict, {
            "kind": r["kind"], "id": str(r["id"]), "t": float(r["t"]),
            "artist": r.get("artist"), "title": r.get("title"), "value": r.get("value"),
            "tier": r.get("tier"), "flip": int(bool(r.get("flip"))),
            "checked": int(bool(r.get("check"))), "conf": r.get("conf"),
            "why": ", ".join(r.get("why") or []), "method": method_of(job_id, crop),
            "source": r.get("source"), "priced_common": int(priced_common(r)), "crop": str(store.run_dir(job_id) / crop) if crop else "",
            "still": str(store.run_dir(job_id) / "stills" / crop) if crop else "",
            "version": VERSION,
            "correction": correction,
            "catno_fix": (form.get("catno") or "").strip()[:60] or None,
            "pick": pick,
            # where an answer came from: "" a tap, or "pmg chat 2026-12-18" (cg rule)
            "origin": (form.get("origin") or "").strip()[:60]})
        print(f"answer: {job.id} {rkey(r)} verdict={verdict} saved", flush=True)
        fix = store.reviewed(request.state.user, job.id).get(rkey(r)) or {}
        if fix.get("catno_fix") or fix.get("correction") or fix.get("pick"):
            # price the pressing the fix names now (read-only), so pages draw from the cache
            threading.Thread(target=fixes.warm, args=(r, fix, job.kind or "lp"),
                             daemon=True).start()
        return JSONResponse({"verdict": verdict})

    @app.get("/jobs/{job_id}/fixsearch")
    def fix_search(request: Request, job_id: str, q: str = "", whole: int = 0, rk: str = ""):
        """Fix match: Discogs entries for what the owner typed, from the local catalog
        only (no network), the job's format first; a cover picture where one is kept.
        `whole`: only entries with every word (the app's own guess, tried before /closest).
        `rk`: the record being named; what the app read off it helps order the list."""
        job = job_or_404(job_id, request)
        kind = job.kind or "lp"
        out, heads = (fixes.search(q, kind), {}) if whole else fixes.loose(
            q, kind, seen=read_off(job_id, rk))
        return listed(out, heads)

    def read_off(job_id: str, rk: str) -> str:
        f = store.run_dir(job_id) / "ranked.json"
        if not rk or not f.exists():
            return ""
        return next((str(r.get("text") or "")[:600] for r in json.loads(f.read_text())
                     if rkey(r) == rk), "")

    @app.get("/jobs/{job_id}/closest")
    def fix_closest(request: Request, job_id: str, artist: str = "", title: str = "",
                    catno: str = "", label: str = ""):
        """"Name it": entries close to the app's guess when none fits all of it, in groups
        that say how they fit. Local catalog only; nothing is saved."""
        job = job_or_404(job_id, request)
        groups = fixes.closest(artist, title, catno, label, job.kind or "lp")
        for g in groups:
            drawn(g["results"])
        return JSONResponse({"groups": groups}, headers={"Cache-Control": "no-store"})

    @app.get("/jobs/{job_id}/isit")
    def fix_isit(request: Request, job_id: str, artist: str = "", title: str = "",
                 catno: str = "", label: str = "", rk: str = ""):
        """"Is it this?": the one entry closest to the app's guess, and which of the label
        and the number read off the record it shares. {} when nothing comes close.
        `rk`: the record; everything the app read off it counts too."""
        job = job_or_404(job_id, request)
        text = read_off(job_id, rk).replace("|", " ")
        b = fixes.best(artist, title, catno[:60], label[:120], job.kind or "lp", text)
        return JSONResponse(drawn([b])[0] if b else {}, headers={"Cache-Control": "no-store"})

    @app.get("/jobs/{job_id}/alike")
    def fix_alike(request: Request, job_id: str, refs: str = ""):
        """Results that read the same: what differs, from Discogs (read-only)."""
        job = job_or_404(job_id, request)
        return JSONResponse(fixes.alike(refs.split(",")[:5], job.kind or "lp"),
                            headers={"Cache-Control": "no-store"})

    def listed(out: list[dict], heads: dict | None = None):
        return JSONResponse({"results": drawn(out), "heads": heads or {}}, headers={"Cache-Control": "no-store"})

    def drawn(out: list[dict]) -> list[dict]:
        for c in out:
            f = art_dir / f"{c['release_id']}.jpg"
            c["thumb"] = f"/art/{c['release_id']}?t=1" if art.thumb_path(f).exists() else ""
            p = fixes.price(str(c["release_id"]), fetch=False)  # the cache only
            c["price"] = (f"{money(p['value'])} lowest asking · {p['for_sale']} for sale"
                          if p and p.get("value") is not None else "")
        return out

    def method_of(job_id: str, crop: str) -> str:
        """Which stage named this crop (ocr, vlm, claude-...), from the run's predictions."""
        run = store.run_dir(job_id)
        for name in ("predictions_claude.json", "predictions_vlm.json", "predictions_ocr.json"):
            f = run / name
            if crop and f.exists():
                hit = next((e for e in json.loads(f.read_text()) if e.get("crop") == crop), None)
                if hit:
                    return str(hit.get("method") or "")
        return ""

    art_dir = root / (cfg.get("art") or {}).get("dir", "data/art")

    @app.get("/art/{rid}")
    def cover_art(rid: str, t: int = 0):
        """A catalog cover picture fetched by `cg art` (Discogs, kept on the box)."""
        if not rid.isdigit():
            raise HTTPException(404)
        f = art_dir / f"{rid}.jpg"
        f = art.thumb_path(f) if t else f
        if not f.exists():
            raise HTTPException(404)
        return FileResponse(f, media_type="image/jpeg",
                            headers={"Cache-Control": "max-age=604800"})

    @app.get("/art/{rid}/{n}")
    def entry_picture(rid: str, n: str, t: int = 0):
        """Picture `n` of a Discogs entry a search lists, fetched once and kept on the box."""
        if not rid.isdigit() or n not in ("0", "1", "2", "3", "4", "5"):
            raise HTTPException(404)
        f = entry_file(rid, int(n))
        if f is None:
            raise HTTPException(404)
        return FileResponse(art.thumb_path(f) if t else f, media_type="image/jpeg",
                            headers={"Cache-Control": "max-age=604800"})

    def entry_file(rid: str, n: int) -> Path | None:
        f = art_dir / "entries" / f"{rid}-{n}.jpg"
        if f.exists():
            return f
        pics = [i.get("uri") for i in fixes.release(rid).get("images") or [] if i.get("uri")]
        try:
            ok = n < len(pics) and art.save(art.http_fetch(pics[n]), f, int(
                (cfg.get("art") or {}).get("side", 600)), int(web["thumb_px"]))
        except OSError:
            ok = False
        return f if ok else None

    @app.get("/jobs/{job_id}/beside")
    def fix_beside(request: Request, job_id: str, refs: str = "", rk: str = ""):
        """The still of record `rk` lined up with each entry's photo of the same side, and
        where the label's codes sit (web/beside.py). Made once, then kept with the crate."""
        from crategoblin.web import beside

        job, run = job_or_404(job_id, request), store.run_dir(job_id)
        refs = [x for x in refs.split(",")[:5] if re.fullmatch(r"[rm]\d{1,12}", x)]
        rec = next((r for r in json.loads((run / "ranked.json").read_text()) if rkey(r) == rk),
                   None) if (run / "ranked.json").exists() else None
        crop = (rec or {}).get("crop") or ""
        if not refs or not crop or not (run / crop).exists():
            return JSONResponse({})
        stem = f"{Path(crop).stem}-{'-'.join(refs)}"
        kept = run / "beside" / f"{stem}.json"
        if not kept.exists():
            rids = {x: str((fixes.entry(x, job.kind or "lp") or {}).get("release_id") or "") for x in refs}
            pics = {x: [f for n in range(6) if (f := entry_file(i, n))] if i else [] for x, i in rids.items()}
            got = beside.compare(run / crop, pics, kept.parent, stem,
                                 int((cfg.get("name_search") or {}).get("same_side", 40)))
            if not all(pics.values()):  # a photo that could not be fetched: look again next time
                return JSONResponse(got)
            kept.parent.mkdir(exist_ok=True)
            kept.write_text(json.dumps(got))
        return JSONResponse(json.loads(kept.read_text()))

    @app.get("/jobs/{job_id}/onlabel/{name}")
    @app.get("/jobs/{job_id}/beside/{name}")
    def made_picture(request: Request, job_id: str, name: str):
        job_or_404(job_id, request)
        f = store.run_dir(job_id) / request.url.path.split("/")[-2] / name
        if not SAFE_NAME.fullmatch(name) or f.suffix != ".jpg" or not f.exists():
            raise HTTPException(404)
        return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})

    @app.get("/jobs/{job_id}/sticker/{name}")
    def sticker(request: Request, job_id: str, name: str):
        """The shop's sticker a price was read off, cut out of the record's picture; made once
        and again when the stickers were read anew."""
        job_or_404(job_id, request)
        run = store.run_dir(job_id)
        box = (storenote.load(run).get(name) or {}).get("box") if SAFE_NAME.fullmatch(name) else None
        if not web.get("sticker_picture") or not box or not (run / name).exists():
            raise HTTPException(404)
        out = run / "sticker" / name
        if not out.exists() or out.stat().st_mtime < (run / storenote.FILE).stat().st_mtime:
            out.parent.mkdir(exist_ok=True)
            storenote.cut(run / name, box, out)
        return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "no-cache"})

    @app.get("/jobs/{job_id}/frame/{ms}")
    def frame(request: Request, job_id: str, ms: int):
        """One small frame of the clip at `ms` (the "Find it" strip), made once."""
        job = job_or_404(job_id, request)
        if ms < 0 or (job.seconds and ms > job.seconds * 1000 + 500):
            raise HTTPException(404)
        out = store.run_dir(job_id) / "frames" / f"{ms}.jpg"
        if not out.exists():
            import cv2

            from crategoblin.video.decode import frame_at

            video = store.video(job)
            if not video.exists():
                raise HTTPException(404)
            try:
                img = frame_at(video, ms / 1000, int(web.get("find_width", 360)))
            except Exception:  # noqa: BLE001 - a frame past the end, an unreadable clip
                raise HTTPException(404) from None
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".tmp.jpg")
            cv2.imwrite(str(tmp), cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                        [cv2.IMWRITE_JPEG_QUALITY, 80])
            tmp.replace(out)
        return FileResponse(out, media_type="image/jpeg",
                            headers={"Cache-Control": "max-age=604800"})

    @app.get("/jobs/{job_id}/still/{name}")
    def still(request: Request, job_id: str, name: str):
        """The sharpest full-size frame of a record's stretch of video (made once)."""
        from crategoblin.web import still as still_mod

        job = job_or_404(job_id, request)
        if not SAFE_NAME.fullmatch(name):
            raise HTTPException(404)
        run = store.run_dir(job_id)
        out = still_mod.make(store.video(job), run, name, run / "stills" / name,
                             float(web.get("still_window_seconds", 1.0)) / 2,
                             int(web.get("still_quality", 92)),
                             pick_width=int(web.get("still_pick_width", 0)),
                             max_change=float(web.get("still_max_change", 0)))
        if out is None:  # no video to cut it from (a live crate): the phone's own picture
            if not (run / name).is_file():
                raise HTTPException(404)
            return FileResponse(run / name, media_type="image/jpeg",
                                headers={"Cache-Control": "no-cache"})
        return FileResponse(out, media_type="image/jpeg",
                            headers={"Cache-Control": "max-age=86400"})

    @app.get("/jobs/{job_id}/step")
    def step_frame(request: Request, job_id: str, t: float, crop: str = ""):
        """Step through a record's stretch of video: the frame at `t` (snapped to [web]
        step_seconds), within the record's segment and step_margin_seconds either side;
        decoded on demand (crategoblin.video.decode, one box-wide slot) and kept on disk."""
        import cv2

        from crategoblin.video.decode import frame_at
        from crategoblin.web import still as still_mod

        job = job_or_404(job_id, request)
        if not SAFE_NAME.fullmatch(crop):
            raise HTTPException(404)
        run, video = store.run_dir(job_id), store.video(job)
        seg = still_mod.segment_of(run, crop)
        if seg is None or not video.exists():
            raise HTTPException(404)
        step = float(web.get("step_seconds", 0.25))
        margin = float(web.get("step_margin_seconds", 1.0))
        lo = max(float(seg.get("t_start", seg["t"])) - margin, 0.0)
        hi = float(seg.get("t_end", seg["t"])) + margin
        t = round(round(min(max(t, lo), hi) / step) * step, 2)
        out = run / "steps" / f"{t:08.2f}.jpg"
        if not out.exists():
            try:
                img = frame_at(video, t, width=int(web.get("step_width", 1080)))
            except ValueError:
                raise HTTPException(404) from None
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".tmp.jpg")
            cv2.imwrite(str(tmp), cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                        [cv2.IMWRITE_JPEG_QUALITY, int(web.get("still_quality", 92))])
            tmp.replace(out)
        return FileResponse(out, media_type="image/jpeg", headers={
            "Cache-Control": "max-age=86400", "X-Frame-T": str(t)})

    # ---- tus resumable upload ---------------------------------------------------------

    def log(msg: str) -> None:
        """One line per upload step in the service journal (ids and sizes only)."""
        print(msg, flush=True)

    @app.options("/files")
    def tus_options():
        return Response(status_code=204, headers={
            **TUS, "Tus-Version": "1.0.0", "Tus-Extension": "creation",
            "Tus-Max-Size": str(limit)})

    @app.post("/files")
    def tus_create(request: Request):
        h = request.headers
        try:
            size = int(h.get("Upload-Length", ""))
        except ValueError:
            raise HTTPException(400, "Upload-Length required") from None
        if not 0 < size <= limit:
            raise HTTPException(413, "video too large")
        meta = _metadata(h.get("Upload-Metadata", ""))
        name = meta.get("filename", "video.mov")
        name = Path(name).name[:120] or "video.mov"
        if Path(name).suffix.lower() not in VIDEO_TYPES:
            raise HTTPException(415, "not a video file")
        # the same clip picked again after its upload stopped (left the page, phone locked):
        # hand back that upload, so it carries on from the bytes already here
        again = store.unfinished(request.state.user, name, size)
        if again:
            log(f"upload {again.id} picked again at {again.received} of {size}")
            return Response(status_code=201, headers={
                **TUS, "Location": f"/files/{again.id}", "X-Job": again.id})
        if store.active(request.state.user) >= int(web.get("max_active_jobs", 3)):
            raise HTTPException(429, "finish or wait for the videos already sent")
        # "kind 45" in the metadata: a stack of 7-inch singles (45s mode); LP otherwise
        job = store.create(name, size, request.state.user, meta.get("kind", "lp"))
        flow.filed(job, meta.get("visit", ""))
        store.video(job).touch()
        log(f"upload {job.id} created: {size} bytes, kind {job.kind}")
        return Response(status_code=201, headers={
            **TUS, "Location": f"/files/{job.id}", "X-Job": job.id})

    @app.head("/files/{job_id}")
    def tus_head(request: Request, job_id: str):
        job = job_or_404(job_id, request)
        return Response(status_code=200, headers={
            **TUS, "Upload-Offset": str(job.received), "Upload-Length": str(job.size),
            "Cache-Control": "no-store"})

    @app.patch("/files/{job_id}")
    async def tus_patch(job_id: str, request: Request):
        job = job_or_404(job_id, request)
        if job.status != "uploading":
            raise HTTPException(409, "upload already complete")
        if request.headers.get("Content-Type") != "application/offset+octet-stream":
            raise HTTPException(415, "Content-Type must be application/offset+octet-stream")
        if int(request.headers.get("Upload-Offset", -1)) != job.received:
            return Response(status_code=409, headers={**TUS, "Upload-Offset": str(job.received)})
        path, got = store.video(job), job.received
        from starlette.requests import ClientDisconnect

        with path.open("r+b") as fh:
            head = fh.read(min(got, 12))  # what an earlier chunk already wrote
            fh.seek(got)
            try:
                async for chunk in request.stream():
                    if got + len(chunk) > job.size:
                        raise HTTPException(413, "more bytes than Upload-Length")
                    if len(head) < 12:  # the first bytes must look like a video
                        head = (head + chunk)[:12]
                        if len(head) >= 12 and not video_magic(head):
                            store.update(job.id, status="failed", error="not a video file")
                            raise HTTPException(415, "not a video file")
                    fh.write(chunk)
                    got += len(chunk)
            except ClientDisconnect:
                # the phone went away mid-chunk (screen locked, app switched): keep what
                # arrived, so the upload resumes from there instead of from zero
                fh.flush()
                store.update(job.id, received=got)
                log(f"upload {job.id} cut off at {got} of {job.size} (+{got - job.received})")
                return Response(status_code=204, headers={**TUS, "Upload-Offset": str(got)})
        if 0 < got < 12 and got == job.size:
            store.update(job.id, status="failed", error="not a video file")
            raise HTTPException(415, "not a video file")
        done = got == job.size
        log(f"upload {job.id} chunk {job.received}->{got} of {job.size}")
        extra = {}
        if done:
            from starlette.concurrency import run_in_threadpool

            from crategoblin.video.decode import recorded

            fp = await run_in_threadpool(fingerprint, path, job.size, fp_mb)
            sha = await run_in_threadpool(sha256_of, path)
            first = store.same_video(job.owner, sha256=sha, not_id=job.id)
            if first:  # the same video again: no second pass, open the first one
                path.unlink()
                extra = {"status": "done", "same_as": first.id, "finished": time.time()}
            else:
                when, seconds = recorded(path)
                short = seconds is not None and seconds < float(web.get("min_clip_seconds", 5))
                extra = {"status": "short" if short else "queued", "recorded": when,
                         "seconds": seconds}
            extra.update(fingerprint=fp, sha256=sha)
        store.update(job.id, received=got, **extra)
        if done and extra["status"] != "done":
            flow.uploaded(store.get(job.id))
        if done and extra["status"] == "queued":
            worker.poke()
        return Response(status_code=204, headers={**TUS, "Upload-Offset": str(got)})

    return app


def lan_listeners(web: dict) -> set[tuple[str, int]]:
    """(address, port) of each LAN listener; none unless [web] lan_listen names some."""
    return {(h, int(web.get("lan_port", 8797))) for h in web.get("lan_listen") or []}


def client_ip(peer: str, forwarded: str, proxies: set[str]) -> str:
    """Who is asking: the socket's peer, or, only when that peer is a trusted proxy, the
    last address the proxy added to X-Forwarded-For."""
    if peer in proxies and forwarded.strip():
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        for h in reversed(hops):
            if h not in proxies:
                return h
    return peer


TAILNET = ipaddress.ip_network("100.64.0.0/10")


def source_class(request) -> str:
    """Where a request came from, in one word: never the address itself."""
    try:
        addr = ipaddress.ip_address(request.client.host if request.client else "")
    except ValueError:
        return "unknown"
    if getattr(request.state, "via_access", False):
        return "online"
    if addr.is_loopback:
        return "loopback"
    if addr.version == 4 and addr in TAILNET:
        return "tailscale"
    return "lan" if addr.is_private else "other"


# the live API's refusals (live_api.py), as classes for the journal
REFUSALS = (("too large", "too large"), ("too many stills", "too large"),
            ("more bytes than size", "too large"), ("jpeg expected", "bad content type"),
            ("not a video file", "bad content type"), ("json body expected", "bad body"),
            ("bad content-length", "bad body"), ("no such visit", "unknown visit"),
            ("not a live crate", "unknown crate"), ("no such job", "unknown crate"),
            ("crate is closed", "crate closed"), ("out of range", "bad still"),
            ("size changed", "upload out of step"), ("not now", "upload out of step"),
            ("offset", "upload out of step"), ("forbidden", "refused"))


def refusal_class(body: bytes) -> str:
    text = body.decode("utf-8", "replace").lower()
    return next((c for k, c in REFUSALS if k in text), "other")


def allowed(ip: str, nets: list) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in n for n in nets)


def _bind(host: str, port: int):
    import socket

    fam = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(fam, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    # a LAN or VPN address may not be up yet at boot: bind to it anyway
    if fam == socket.AF_INET:
        sock.setsockopt(socket.IPPROTO_IP, getattr(socket, "IP_FREEBIND", 15), 1)
    sock.bind((host, port))
    sock.listen(2048)
    sock.set_inheritable(True)
    return sock


STOP = 8  # seconds a restart waits for requests under way (a video may stream for an hour)


def serve(cfg: dict, root: Path) -> None:
    import uvicorn

    from crategoblin.web.worker import cli_runner

    web = cfg["web"]
    app = create_app(cfg, root, cli_runner(web))
    lan = sorted(lan_listeners(web))
    if not lan:
        uvicorn.run(app, host=web["host"], port=int(web["port"]), log_level="warning",
                    timeout_graceful_shutdown=STOP)
        return
    # one process, one job queue: the tunnel's listener and the LAN ones share it
    sockets = [_bind(web["host"], int(web["port"]))]
    for host, port in lan:
        try:
            sockets.append(_bind(host, port))
            print(f"also on http://{host}:{port} (LAN, private addresses only)", flush=True)
        except OSError as e:
            print(f"LAN listener {host}:{port} not started: {e}", flush=True)
    uvicorn.Server(uvicorn.Config(app, log_level="warning",
                                  timeout_graceful_shutdown=STOP)).run(sockets=sockets)
