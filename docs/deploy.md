# Putting crategoblin online (app.crategoblin.com)

The app stays on this box. Cloudflare Tunnel carries `app.crategoblin.com` to
`127.0.0.1:8790`, and Cloudflare Access lets only you in. No port is opened on the
router, and the app refuses any request that Access did not sign.

```
phone ──https──▶ Cloudflare Access (your email only) ──tunnel──▶ 127.0.0.1:8790 web app
                                                                    │
                                                        127.0.0.1:8000 vLLM (GPU 1)
```

There are two ways to run the web app. Pick one:

- **A. systemd user units** (simplest, no Docker): steps 1, 2, 4, 5.
- **B. Docker** (`compose.yaml`): steps 1, 3, 4, 5. vLLM still runs from its user unit.

Steps marked **(sudo)** are the only ones that need an admin password.

## 1. Let your services run while you're logged out (sudo)

```bash
sudo loginctl enable-linger $USER
```

## 2. vLLM and the web app as user services (A, and vLLM for B)

```bash
mkdir -p ~/.config/systemd/user
cp deploy/systemd/crategoblin-vllm.service ~/.config/systemd/user/
cp deploy/systemd/crategoblin-web.service ~/.config/systemd/user/   # A only
systemctl --user daemon-reload
systemctl --user enable --now crategoblin-vllm
systemctl --user enable --now crategoblin-web                        # A only
```

Stop any hand-started `vllm serve` first, or the unit can't take port 8000.

## 3. Docker (B only)

Add yourself to the docker group, install the NVIDIA container toolkit, then build and
start the app:

```bash
sudo usermod -aG docker $USER          # (sudo) then log out and back in
sudo apt-get install -y nvidia-container-toolkit   # (sudo) needs NVIDIA's apt repo set up
sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker  # (sudo)
docker compose up -d --build
```

## 4. The tunnel

```bash
mkdir -p ~/.local/bin
curl -L -o ~/.local/bin/cloudflared \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
chmod +x ~/.local/bin/cloudflared
~/.local/bin/cloudflared tunnel login                 # opens a browser; pick crategoblin.com
~/.local/bin/cloudflared tunnel create crategoblin    # prints the tunnel id
~/.local/bin/cloudflared tunnel route dns crategoblin app.crategoblin.com
cp deploy/cloudflared/config.yml ~/.cloudflared/config.yml
# edit ~/.cloudflared/config.yml: replace both <TUNNEL_ID> with the id printed above
cp deploy/systemd/cloudflared.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now cloudflared
```

## 5. Cloudflare Access: only you

In the Cloudflare dashboard, go to Zero Trust, then Access, then Applications.

1. **Add an application** → Self-hosted. Domain: `app.crategoblin.com`.
2. **Policy**: Action Allow. Include, Emails: `<your email>`. Nothing else.
3. **Copy two values** into this box's own settings file, `~/.config/crategoblin/site.toml`
   (merged over `config.toml` by the web unit; not in git):
   ```toml
   [web]
   require_access = true
   access_team_domain = "<team>.cloudflareaccess.com"
   access_aud = "<AUD tag>"
   ```
   Both show in the login link an unsigned visit to `https://app.crategoblin.com` is
   sent to: the host is the team domain and `kid=` is the AUD tag. The dashboard also
   shows the AUD tag on the application's page.
4. **Restart the app**:
   `systemctl --user restart crategoblin-web` (A) or `docker compose restart` (B).

From then on, every request must carry a token from Access that is signed with the
team's keys, made for this application and not expired. Anything else gets 403,
including a request that reaches port 8790 without going through the tunnel. Each
person sees only their own videos and results.

## Check it

```bash
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8790/   # 403 once require_access is on
systemctl --user status crategoblin-vllm crategoblin-web cloudflared
```

Then open `https://app.crategoblin.com` on the phone. Access asks for your email and
sends a code; after that you land on the upload page.

## Updating the box: it deploys from `main`

The live folder tracks `main` (since 2026-12-12). Work happens on branches; a change
goes live only once it is merged into `main`. When no job is uploading, queued or
running:

```bash
cd ~/claude-projects/crategoblin
.venv/bin/python - <<'PY'   # back up the job list first (sqlite's online backup)
import sqlite3, time
src = sqlite3.connect("data/web/jobs.db")
dst = sqlite3.connect(time.strftime("data/web/jobs.db.bak-%Y%m%d-%H%M%S"))
src.backup(dst)
PY
git fetch origin main && git merge --ff-only FETCH_HEAD
.venv/bin/ruff check . && .venv/bin/pytest -q
scripts/smoke.sh            # end to end on a throwaway copy; do not restart if it fails
systemctl --user restart crategoblin-web
```

`scripts/smoke.sh` (scripts/smoke.py, `[smoke]` in config.toml) starts a throwaway copy of
the app on 127.0.0.1:8799 with its own data dir and the real naming workers (local vision
model, no Claude, no Access, no push). It sends 10 phone stills through `/api/live`, one of
them a Check pressing record, then runs an 8-second clip through the whole video pipeline.
It fails if any live batch failed (`failed` in `/api/live/crates/{id}`), the crate did not
finish, or a video stage failed or logged a traceback. About 40 s; it waits its turn on GPU 1
(`cg guard`). Added 2026-12-14 after a live-only crash (price suggestions in the resident
worker) passed every unit test.

Then the checks above: 403 on 127.0.0.1:8790 without a token, the public address
redirects to Access, and the Tailscale listener answers. `site.toml`, `.env`,
`data/web/vapid.pem` and everything under `data/` stay out of git.

## Limits that apply online (`[web]` in config.toml)

- `max_upload_mb`: the largest video accepted (default 4000).
- Uploads must be video files: a `.mov`, `.mp4`, `.m4v`, `.mkv` or `.webm` name, and the
  first bytes must look like one.
- `max_active_jobs`: videos one person can have uploading, waiting or running at once
  (default 3).
- `chunk_mb`: upload pieces stay under Cloudflare's 100 MB request limit.
- Claude spend per video and overall stays capped by `[budget]` and `[claude]`.

## Store visits and phone alerts (redesign)

- New tables `visits` and `crates` (and `push`, `alerted`) are added to `data/web/jobs.db`
  on start. They sit beside `jobs`, which is unchanged, so an older build still runs on
  the same file. Videos sent before visits existed are filed into one visit per day.
- Install the new dependency once: `.venv/bin/pip install 'pywebpush>=2.0'`. Without it
  the app runs and alerts stay off.
- Alerts on an iPhone: open the app in Safari over https (app.crategoblin.com), Share ›
  Add to Home Screen, open it from the Home Screen, tap "Turn on alerts". The signing
  key is made on first use in `data/web/vapid.pem` (or set `CG_VAPID_KEY` in `.env`).
- Store names come from OpenStreetMap's Overpass API: the phone's location (or the
  video's GPS) is sent there. The owner agreed 2026-12-12; `[places] provider = "none"` turns it off.
- The phone's location prompt needs https; on the plain-http Tailscale address the store
  name is typed, or filled in later from the first video's GPS.

## pmg's standing rule for safe fixes (2026-12-18)

The coordinator asked pmg on 2026-12-17: "may I put fixes live without asking you each time, when
they are tested on your checked records, cost $0, have a backup and a tested undo, and change no
record you answered yourself? I would tell you afterwards what changed. I would still ask before
deleting anything, spending on paid lookups, writing answers or Bought marks for you, or changing
anything on Discogs or Cloudflare." pmg answered "yes" (2026-12-18 17:57Z). The coordinator
restated the rule to pmg ("From now on, safe fixes go live without asking you first, and you'll
get a note afterwards on what changed"), and pmg's reply to that (17:58Z) did not object.

So a fix goes live without a new ask when all of these hold:
- measured clean on the answer keys;
- $0;
- backup first, tested undo;
- changes no row pmg answered;
- deployed only while the app is idle.

pmg is told afterwards. Still asked first: deletions, paid lookups, writing answers or Bought for
pmg, and anything on Discogs or Cloudflare.

## pmg's chat answers: one way in, checked before every deploy (2026-12-18)

pmg: "that seems a bit careless huh?". Some of their Dec 15 chat answers had gone into
eval/truth only, never into the app.
- **One way in:** `cg rule JOB T --origin "pmg chat YYYY-MM-DD" [--right | --name "A - T"]
  [--pick r123|m123] [--row repeat|after|none] [--pressing ID|held] [--note ...]`. It posts to
  the app's own /rate and /mark, the same as a tap in Review, so a pick is priced too, and the
  answer carries its origin. Run it with the site overlay
  (`CG_CONFIG_OVERLAY=~/.config/crategoblin/site.toml`). The answer key is updated after, to
  match what the app shows.
- **The check** is `cg keycheck` (web/keycheck.py). It runs in the deploy smoke test, which
  fails on a mismatch, and nightly after `cg refresh`, which writes data/web/keycheck.txt.
  Every answer-key row of pmg's must show in the app: that name in the span, or a row pmg
  joined, took out, or marked Wrong with no name.
- **Its limits:** it doesn't check pressings, and a span the app has no row for is listed
  separately (a record the app never listed).
- **Pressings too (2026-12-18):** where a key names a pressing (release_id), the app must show
  it: the row's own release, pmg's pick, the pressing pmg marked, or the catalog number pmg gave
  (Fix details). Rows pmg held, or whose pressing the key leaves "not pinned", aren't checked.
  A name shown up to 2 s outside the key's span counts as shown.
