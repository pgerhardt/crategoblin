# Live crates: the name first, then the price (2026-12-15)

Measured on a live crate of this day: reading a batch took 2 to 4 s once the box was quiet,
but its records reached the phone 50 to 80 s after the picture at worst. Two causes:

- A batch's records were only listed once the whole batch was priced, and prices share
  Discogs' limit of 60 requests a minute.
- `cg identify` waited up to 30 s for the price request in flight before it wrote the names.
  Batches b0008 and b0009 read in about 3 s and were "named in" 34 s.

Now the names are written first and the wait comes after (`Warmer.halt`), and the crate's
answer to the phone lists names of batches still being priced (`Live.named`), with "…" for the
price. They are never a find, raise no alert, and are not in `ranked.json`; the priced row takes
their place. The phone app needs no update. Prices themselves do not come sooner.

Not yet timed on a real crate after the change.

## Video against stills on a weak connection

In the store the same day, four crates' videos sent 0 bytes in 14 minutes: pieces of 16 MB, one
per crate side by side, were each cut off and started over, while stills waited (median 6.8 s to
send one, 10% over 54 s, 46 cut off). Now the box asks for 4 MB
pieces, which builds already on a phone follow too (they ask before each piece), and it still
takes pieces up to 32 MB, so one cut at 16 MB before the change is not refused. A new app build
also sends every still first, then one video at a time, oldest crate first, from ended crates
only. The app part has not been compiled here.
