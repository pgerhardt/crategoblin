# A Review that can be finished (2026-12-15)

pmg, after filming nine crates at one shop: "Getting a few hundred records to manually review
kind of blew up my app ... I can't tell if I need to review 249 records or 129", and "I can't
view my three different spots by tapping visits".

## What changed
- Visits and Review open at their start every time (nav.js): the tabs used to reopen the page
  last left open there, so Visits showed one visit's list for good.
- Review is about one visit, the latest. It asks only where the answer could change what to buy
  (`Flow.asks`): a want-list hit, an open pressing question or an unsure name worth
  `[review] ask_from` or more if right. A doubt about the price alone is no question.
- Everything else unsure or unnamed stays in the visit's list and under "Everything else (N)".
  Older visits are listed below, each with its own number.
- One number, "N to review", in the header, the tab's badge, the phone app's badge
  (`/api/review/waiting`) and the visit: the cards on Review's first page.
- `[price_trust] few_owners`: a price from an entry that 3 people or fewer own, and as few want,
  is a thin market. "Best Of The Pointer Sisters" was shown at $1,043 from a Japanese pressing
  with 1 owner, and led the Finds. Only that row changed on all visits
  (5 would also have taken "The Barefoot Boy", $12.80, off the Finds; 3 does not).

## Choosing ask_from
Waiting on the latest visit (520 records, 174 waited before), all visits' old total 249:

| ask_from | asked | everything else |
|---|---|---|
| $5 | 24 | 150 |
| **$10** | **12** | 162 |
| $15 | 6 | 168 |
| $20 | 5 | 169 |

Against the 229 answers pmg had given by then: $10 would have asked 14 of them, $5 23, $20 10. The answers it would not have asked made two finds: an unnamed
45 ("Save The Last Dance For Me", $10) and one album filmed twice, shown at $1.20 and $12 once
confirmed. None of the thresholds would have caught those two; $10 is the Finds line, so it is
the default.

## Links to confirm a claim (`web/links.py`)
Every Review card and record page links its own Discogs page (the pressing when known, else the
album; both pressings while a pressing question is open) and, apart from it, where its price
comes from: the copies for sale, named as such ("the 1 copy for sale", "cheapest of 12"), or
"Discogs' suggestion for VG". A possible promo or misprint links the pressing it speaks of. The
iPhone app's web view dropped links that want a new page: nav.js opens them in place there, and
the app itself (ios, next build) hands Discogs and the like to Safari.

## The $1,043 match itself (`rank.whole_album`, `[album] lone_entry`)
The title was read "Best of ..."; the catalog's exact hit was a Japanese entry outside any album,
not "The Best Of The Pointer Sisters" (master 119332). Now, on LPs, an entry outside any album
gives way to the one LP album of that very title (leading article aside) and artist, unless the
entry's own number was read. Six records change over every stored LP crate, all to the right
album (Pointer Sisters, Saturday Night Fever, Country Million Sellers, Marching Along Together,
Concert By The Sea, Alley Cat / Green Onions); `cg eval` is unchanged on the four keyed videos
it touches. Run before answered rows are put back, so an answered row keeps its match.
