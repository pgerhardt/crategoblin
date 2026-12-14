# Pressing Check, stage 0: sought-after editions on the answer-key albums (2026-12-14)

Albums: every sure master row in the keyed crates (12 LP, 6 of 45s) whose name the key
confirms (title fit 80 or more at that time), one per master: **261 albums**. Read from
the Discogs answers already cached (versions, marketplace stats, price suggestions, release
details); the recorded fields are those of the master's versions list (label, catalog
number, country, year, format text) plus barcode and runout from release details.

| | albums |
|---|---|
| one vinyl edition | 11 |
| two or more vinyl editions | 250 |
| ... no edition collectors want more than most (want_ratio 0.3, min_want 5) | 126 |
| ... a wanted edition, but no opportunity by the stage 1 rule | 120 (32 of them with no sold-based figure from Discogs) |
| **... a sought-after edition** (sold-based gap ≥ $15 and 2x, wanted) | **4** |

The four, and what tells the sought-after edition from the common one in the data:

| Album | Sought-after | Common | Differs in |
|---|---|---|---|
| Logos, Firesides And Guitars | 1974 Audio House AHSPL 113L74: sold-based VG $222, 1 for sale at $200, 143 want | 2014 Out-Sider OSR025: $11 | label, catalog number, country, year, barcode |
| Various, White Nights (soundtrack) | 1985 Atlantic 781273-1: $33, 1 at $64, 12 want | 1985 Atlantic 81273-1-E: $11 | catalog number, country, barcode |
| Petra, Petra | A&M SP-5061: $24, none for sale, 37 want | Myrrh MST-6527: $4.50 | label, catalog number, runout |
| The Diamonds, America's Famous Song Stylists | 1959 Wing MGW-12114: $30, 1 at $30, 11 want | 1959 Wing MGW 12114: $5.29 | country only |

So on these keys a sought-after edition is rare (4 of 261), and when there is one the label
or catalog number (things on the front or spine, read at the bin) tells it apart in 3 of 4;
the fourth differs only by country, which the front rarely shows. Barcode or runout is
recorded for 3 of 4 but needs the record in hand. Stage 1 builds its choices from these
fields in that order (label + catalog number, catalog number, year/country/mono-stereo).

Script: scripts/stage0_pressings.py (cache only, no requests).
