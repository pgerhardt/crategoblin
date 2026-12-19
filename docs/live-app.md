# Live iPhone app (live mode step 2)

The iPhone app films a crate, spots each new cover on the phone, and sends one ~1024 px
still per record to the box while you keep flipping. The box names and prices each still
as it arrives and alerts on Gold+ and want-list finds right away. The full 4K video
follows later on Wi-Fi and re-runs the crate the normal way (with the Claude fallback);
its results replace the live ones, and it alerts only finds the live pass missed.

Measured basis (docs/overnight-2026-12-13.md, section 5): a 1024 px still names as well as
4K frames (77.7 vs 77.8 % right, local naming); about 3.4 s per record from still to name.

## Pieces

| Piece | Where |
|---|---|
| Box API (`/api/live/*`) | src/crategoblin/web/live_api.py |
| Naming stills as they come, alerts per record | src/crategoblin/web/live.py, `cg live-worker` |
| Settings | `[live]` in config.toml; the segmenter's numbers come from `[video]` via `/api/live/hello` |
| iPhone app (SwiftUI, iOS 17+) | ios/CrateGoblin.xcodeproj, ios/CrateGoblin/ |
| Segmenter parity check (Swift vs Python) | ios/SegmenterCheck (`swift test`), tests/fixtures/segmenter_parity.json |
| Review count for the app's badge | `GET /api/review/waiting`, src/crategoblin/web/flow.py |

### GET /api/review/waiting

`{"waiting": 69, "unnamed": 61}`: how many cards wait in this person's Review (the number on the
web Review tab), and how many of those have no name yet. Sign-in as for `/api/live/*`. Meant to be
polled every 30 seconds and when the app comes to the front: it is counted again only after an
answer or a change to the crates, or once a minute.

## How a crate flows

1. Start visit (location sent; the box names the store from OpenStreetMap).
2. Record: the app makes a live crate on the box (`POST /api/live/crates`), films HEVC
   (4K60 by default, SDR) with the cover band outlined on screen, and runs the box's
   cover-change segmenter on ~10 frames a second (a Swift port of video/segment.py).
3. Each finished cover: its sharpest frame becomes a JPEG still (plus Apple Vision text
   lines, kept beside it), saved on the phone and posted to
   `/api/live/crates/{id}/stills?seq=&t=&sharp=`. The box keeps each seq once, so retries
   are safe. While the app is open, stills go straight out; when it goes to the
   background, the rest go through a background URLSession (keeps sending when locked).
4. The box names stills in batches of up to 6 through one long-lived `cg live-worker`
   (OCR engine, catalog and Discogs client stay open), merges them into the crate's
   ranked.json, and sends one web-push alert per new find. The video worker waits while
   stills are queued. Live naming is local only (OCR + Qwen3-VL); no Claude.
5. Stop: the app tells the box how many stills it will send; the crate closes once they
   are all named (or after 30 quiet minutes). Keeper scores and cover art follow.
6. On Wi-Fi the app sends the full video in 16 MB pieces (`PUT .../video?offset=&size=`,
   resumable). The box then re-runs the crate in full, swaps the results in when done, and
   alerts only finds not already sent live.

## Reaching the box

- Default: the Tailscale listener, `http://100.126.74.24:8797` (Tailscale on the phone).
  No Cloudflare there; private addresses only; acts as the box's one signed-in person.
- Online (`https://app.crategoblin.com`): needs a Cloudflare Access **service token**
  (Zero Trust > Access > Service credentials), a "Service Auth" policy on the app, and the
  token's Client ID mapped to pmg's email in the box's site.toml:
  `[web] access_service_owners = {"<client id>" = "<email>"}`. Not set up yet.
- Alerts with the phone locked come from the existing web push to the Home Screen web app
  (same owner). The native app shows its own banner and haptic while open. Native push
  needs the $99/yr Apple account; not bought.
- Every alert is also kept on the box (table alert_log), phone or not (2026-12-19). Settings
  lists the latest five, has "Send a test alert" once a phone is signed up, and shows how to
  sign one up. `GET /api/alerts?since=<epoch>` gives this person's alerts newest first, with
  the box's `now` to pass back next time: the native app can show them as its own local
  notifications (UNUserNotificationCenter needs no paid account), while open, during a live
  crate's background upload, and on background refresh when iOS allows one.

## Building on the Mac (free Apple account)

1. `git clone -b <branch> https://github.com/pgerhardt/crategoblin` and open
   `ios/CrateGoblin.xcodeproj` in Xcode 16 or later.
2. Target CrateGoblin > Signing & Capabilities: tick "Automatically manage signing",
   pick your Personal Team. If the bundle id is taken, change `com.pgerhardt.crategoblin`.
3. Plug in the iPhone, trust the Mac, turn on Developer Mode on the phone
   (Settings > Privacy & Security > Developer Mode), pick it as the run destination, Run.
4. First launch on the phone: Settings > General > VPN & Device Management > trust your
   developer certificate. Allow camera, location and notifications.
5. Free-account builds stop opening after 7 days: plug in and Run again.

## Not done yet / known limits

- **"Looks like you've already uploaded this"** (web app, 2026-12-15) is not in this app. It sends
  stills, not a file, so it would need: the video's fingerprint computed on the phone (as
  static/capture.js does), a `GET /lookup` before sending, the question with Yes / No, and
  `POST /jobs/{id}/again` with `transfer=1` or `0` and the visit. The server side is the same call
  the web app uses; the live API's token must be accepted on those two routes.

- Not field-tested on a phone yet; first check: covers spotted vs the full-video run of
  the same crate, and still-to-alert seconds (live/state.json has per-batch timing).
- The phone's Apple Vision text is stored with each still but not used by the box yet.
- The live worker and the video worker each keep their own Discogs rate limit; the video
  worker holds back while stills wait, which keeps them from overlapping in practice.
- A crate whose video never arrives keeps its live results (no Claude fallback, no
  pressing check from video frames).

## Shop prices against online (2026-12-19)

A past visit whose shop prices its records (10 or more sure records with both a shop price
and an online one) opens with "Shop prices: a typical record here is about N× its cheapest copy online": the
median, per record, of shop price over the online price, with a line saying that online is the
cheapest copy for sale on Discogs in any condition (2026-12-19: totals dropped, a few dear
records outweigh the rest of a sum). Under it, the records the shop asks least for: priced within
1.5× of online, or under it, cheapest relative first (at most 8). [web] shop_baseline_min,
shop_baseline_near, shop_baseline_list. Unsure rows and records bought are left out.

Basement Books' nine crates: 220 records with both, $2,023 there against $508 online, about
5× (middle half 3× to 9×). Seven within 1.5×; two under online (Dirty Laundry 45 $3 against
$8.60, Songs Of The Auvergne $6 against $6.94).
