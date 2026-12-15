# Finding a record again in the store (2026-12-15)

The owner was back in the store with a buy list and could not find the records: "Crate 7" means
nothing on a shelf. Two things were added.

- **Where it sits** (`web/place.py`, `spot` on a record): the crate's front record with its
  picture, "45 of 49 from the front" (7-inch: "from the top", the stack as filmed), and the
  records before and after. On every row of Finds and a visit, on search results, on a record's
  sheet and on the crate page. Rows folded into another or discarded are not counted. A live
  crate has no places until it is finished.
- **Search** (`/search`, box on Finds and Visits): every row of every finished crate, not
  Discogs. No word is required; accents, a letter wrong, run-together names ("bopalena") and
  numbers with or without hyphens are forgiven. Unnamed rows are found by what the app thinks
  they may be and by the words it read. Songs on a record find it too (`place.by_song`, from the
  Discogs data already kept: 1,060 of 1,063 named rows have their songs), in their own group.
  Two copies are two results. Names marked wrong are not
  searched.

`/jobs/<id>/front/<crop>` is the whole frame, small (`[web] front_px`) or large (`front_big_px`):
the cover thumbnail cuts the crate away, and the crate's colour is what is recognised first.

Measured on the owner's 22 crates: a search takes about 0.2 s. Positions are by time in the
video, so a stack turned over while filming runs the other way.
