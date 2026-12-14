# Phone walk of the app (2026-12-14)

Headless Chrome at 390x844 over the tailnet listener, read-only (tools/browser/phone.py
fails every non-GET request). Pages: Visits, three visits, Finds, Review (Waiting, Held,
Reviewed), a crate's Review, Unknown covers, Settings, Dig, three record sheets.
Screens: data/review/walk/ (before), data/review/walk-after/ (after); audit.json in each.

## Live bug found first (pmg, 22:57Z): pressing choices did nothing on Review
The pressing buttons were forms inside the Review list; the list's submit handler (added
the same day for the "What is it?" box) cancelled every submit. Fixed in pressing-tap; a
card with a pressing question now asks one thing ("Which pressing is it?", the pressings
with how to tell them, then Wrong record / Hold).

## Every button on a card does what it says (tools/browser/cards.py)
On a test instance over a copy of jobs.db: Right, Hold (save, card leaves, toast, badge
drops, Undo clears and brings the card back), Wrong then each of I don't know / Not on
Discogs / Same record as the one before / Not a record (saved, card leaves, Undo where
offered), a pressing choice (pressing and Right saved together, "Confirmed", Undo clears
both), the frame stepper (› loads a later frame, label "+0.25 s"). 37 checks, all pass.

## Fixed
- Tap targets under 44 px: Settings / Favorites gear (36), back ‹ (15x32), ⋯ menu and its
  items (34), Value/Demand/Music and Play (36), Review chips (36), the choices under
  "What is it?" (28), text boxes and selects (36), Unknown covers Save (28) and Remove (36).
- Titles and artists cut off with "…" on visit rows and Finds ("Firesides And Guit…"):
  now wrap to two lines.
- A visit's "50 to review" counted every unsure name ever, while its link opened 4 cards:
  it now counts the cards still waiting (also on the Visits list).
- Notes from pmg's forwarded file written about a still since remade now say "(written
  about an earlier picture of this record)".

## Stills
Local vision model, crop next to still, "same sleeve?": 40 of the 88 remade stills and 40
untouched ones, all 80 SAME (data/review/stillcheck/); 12 remade ones checked by eye too.

## Judgment calls (docs/questions-for-pmg.md)
- Settings switches: the box is 22 px but the whole row is the label, so the row is the
  target; left as is.
- Tapping a pressed Wrong again clears it ("Cleared."); kept, as for Right and Hold.
- Two-line titles make visit rows a little taller.
