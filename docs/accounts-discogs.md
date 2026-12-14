# Accounts and Discogs: prices per person

pmg, 2026-12-14 (16:10Z–16:12Z): if the app is distributed, each person connects their own
Discogs, and price data is pulled with that person's own limits, ideally by their own app
or phone, not through one shared token. The box keeps identifying records from the dump.

## What stays on the box, for everyone

Identification needs no Discogs account: the catalog (masters, releases, catalog numbers,
labels, kinds) and the release-details table come from the monthly dump, and the vision
model and OCR run locally. Gems' genre table, stills, covers and art stay as they are.

## What is per person

Everything priced from the API: `/marketplace/stats` (or the same numbers from
`/releases/{id}`), `/masters/{id}/versions` (have/want per pressing, and the person's own
want-list flag), `/masters/{id}`, `/marketplace/price_suggestions` (sold-based, needs the
person's seller settings), and the person's want list and collection.

## Built (no keys needed) — price/peruser.py

- **Own cache.** `cache_dir_for(base, identity, owner)`: the owner keeps data/discogs_api
  as it is (their results cannot change); anyone else gets data/discogs_api/users/<sha256
  of the sign-in, 16 hex>/ (no email in a path). No answer is shared across people, not
  even catalog-like ones, since versions carry the person's own want-list flag.
- **Back end 1, box fetch.** `box_client(...)`: the Discogs client asks as the person,
  with an OAuth 1.0a PLAINTEXT header from web/discogs_link.Link and the person's access
  token and secret (users table), into their own cache. The client takes an `auth`
  header function in place of the box token (price/discogs.py). Off until
  DISCOGS_CONSUMER_KEY/SECRET are in .env and the person has linked.
- **Back end 2, client fetch.** `wanted(client, paths)`: the paths a run needs that the
  person's cache lacks (only price and pressing kinds); `ingest(client, answers)`: the
  person's browser or app posts {path: JSON}, written to that person's cache only (only
  those kinds, JSON objects, 2 MB at most each; any "_status" posted is dropped). Ranking
  then reads a cache-only client (`cache_only`) and runs unchanged.
- Tests: tests/test_peruser.py (own caches, no crossing, refused kinds, OAuth header).

Not built yet: wiring a non-owner's run to these (the worker still uses the box client
for every run, which is right while pmg is the only person), and the HTTP routes for back
end 2 (GET the wanted paths for one of the person's jobs, POST answers). The loop takes
rounds: versions first, then the pressings they name, then suggestions; a cache-only
ranking that records the paths it missed gives each round's list.

## Calling api.discogs.com from a browser (checked 2026-12-14)

A preflight from another origin, with an Authorization header, is answered
`access-control-allow-origin: *`, `allow-headers` including `authorization`, methods
including GET, max-age 600. So a web page can call the API directly. Without
authentication `/releases/{id}` now answers 401 (limit header 25/min), so each person needs
their own credentials:

- **Personal access token** (discogs.com/settings/developers): simplest; the person pastes
  it into their own app or browser storage; sent as `Authorization: Discogs token=...`.
  60 requests a minute per person. Nothing secret of ours is involved.
- **OAuth 1.0a**: the consumer secret must never reach a browser or a shipped app. With
  PLAINTEXT signatures the consumer secret is in every request's header, so a client-side
  flow cannot use it. Options: the box signs (back end 1: the box holds the person's
  tokens, requests come from the box's IP, the person's limit is used); or the box hands
  the client a request it has signed (a short-lived Authorization header per request,
  HMAC-SHA1 so the secret stays on the box) and the client sends it. Discogs counts the
  limit per authenticated user, so both use the person's own 60/min.

## The iPhone app

Same as the browser, without CORS: the app can call api.discogs.com with the person's
token (kept in the Keychain), or with box-signed requests for OAuth. It posts the answers
to the box (back end 2) for that person's results only, or ranks on the phone.

## Sold-based prices

`/marketplace/price_suggestions` needs the asking account's seller settings filled in on
Discogs (pmg did this; refusals are remembered for `retry_minutes`). Each person must do
the same; without it they get asking prices only, and Pressing Check judges by asking
prices from 3 or more listings.

## Charging

Selling access needs the Discogs API agreement for commercial use; this per-person setup
is the base for it (no Discogs data from one person's account is shown to another).
