# Sales velocity: placeholder and what to explore next

**Now (M3 first pass).** The `[liquidity]` score is log10 of community wants (summed over a
master's pressings) per copy for sale, clipped to ±1. It moves a record's ranking score by
up to ±35% and shows "sells fast" or "sells slow" at the extremes. It uses only what the
Discogs API returns to a plain token. It measures demand against supply, not sales.

**Known gaps**
- The price is the lowest *asking* price, not what copies sold for. A single overpriced
  listing for an obscure pressing (few wants, 1 to 3 for sale) can look valuable.
- Wrong matches rank high: an odd catalog match is more often a rare, pricey record.
  Exact artist = title matches are the main suspects on the demo video.
- Wants and copies for sale move slowly and say nothing about how often copies change hands.

**To explore**
- Discogs sales history (median and last-sold date) is on the website only; no API found.
- eBay sold listings: Terapeak, or the Marketplace Insights API if access is granted.
- Popsike for high-end records.
- Price suggestions by grade if the owner ever fills in Discogs seller settings (no listing needed).
- Calibrate the weight and cut-offs against real sold data once any source is available.
