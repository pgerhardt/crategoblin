# The nine Basement Books crates replayed again (2026-12-19)

Same replay as docs/store-replay-2026-12-16.md: stills in filming order at filming pace, empty
Discogs, reading and picture caches, the phone's spare pictures sent when asked.

**The unsure figure used from now on:** of the rows the phone app receives for a crate
(/api/live/crates, at most 60 a crate), the share marked unsure, 60 s after the crate ends,
summed over the nine crates (replay/sum.py). It is what the phone shows. The Dec 16 write-up's
"45%" counted whole lists another way; it is not comparable.

| | Dec 16 app | today | today, no spares | today + fix |
|---|---|---|---|---|
| still to name, median / slowest tenth | 8 / 32 s | 9 / 56 s | 8 / 35 s | 8 / 29 s |
| still to price, median / slowest tenth | 21 / 64 s | 31 / 241 s | 25 / 124 s | 23 / 104 s |
| priced within 30 / 60 / 120 s | 70 / 88 / 91 % | 49 / 70 / 89 % | 56 / 80 / 88 % | 62 / 83 / 91 % |
| unsure at crate end | 40% | 43% | 49% | 43% |
| unsure 60 s later | 25% | 33% | 29% | 30% |
| unsure 5 minutes later | 23% | 22% | 24% | 23% |
| finds | the same four | | | |

**Fix (live 2026-12-19 00:46 MST):** second pictures are read only while no first picture of
any crate waits for its price, and priced after every first picture's batch, quick prices
included; a closed crate's extras (cover checks and the rest, minutes each) start each step only
while no crate is being filmed and no still waits.

**Still slower than Dec 16** in the slowest tenth (104 s against 64 s), crates 3 and 4 above all
(crate 3: 231 s against 50 s). Next to look at.
