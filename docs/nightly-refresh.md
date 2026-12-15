# Nightly price refresh (built 2026-12-14; turned on 2026-12-14 at pmg's word: 3 AM Chicago, 600 requests)

`cg refresh` (src/crategoblin/price/refresh.py) re-asks Discogs, read-only, for the answers
the pages price from (each album's master, its common pressings, a pinned pressing) of
crates finished in the last [refresh] days, when the cached answer would go stale within
[refresh] ahead_days. Newest crates first, at most [refresh] budget requests a night (600,
about 11 minutes at 55 a minute). Skipped, and stopped part-way, while an upload, a job, a
live crate or a re-run is in progress. One summary line in the journal:
`refresh: checked=… refreshed=… skipped_busy=… errors=… requests=… minutes=…`.

Effect: a crate of albums seen before prices from the cache the next day (prices are kept
2 days, pressing lists 30), so the 60-a-minute limit matters only for new albums.

To turn it on (pmg's call; nothing below is installed):
1. `enabled = true` under [refresh] in config.toml.
2. Two user units, no sudo (`~/.config/systemd/user/`):

```
# crategoblin-refresh.service
[Unit]
Description=crategoblin nightly price refresh (read-only Discogs)
[Service]
Type=oneshot
WorkingDirectory=/home/pmg/claude-projects/crategoblin
EnvironmentFile=/home/pmg/claude-projects/crategoblin/.env
ExecStart=/home/pmg/claude-projects/crategoblin/.venv/bin/cg guard --resource net -- /home/pmg/claude-projects/crategoblin/.venv/bin/cg refresh
Nice=15
IOSchedulingClass=idle

# crategoblin-refresh.timer
[Unit]
Description=crategoblin nightly price refresh, ~3 AM Chicago
[Timer]
OnCalendar=*-*-* 03:00:00 America/Chicago
RandomizedDelaySec=10m
Persistent=false
[Install]
WantedBy=timers.target
```
3. `systemctl --user daemon-reload && systemctl --user enable --now crategoblin-refresh.timer`
