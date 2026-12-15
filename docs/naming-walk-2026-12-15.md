# Walking the naming screen, 2026-12-15

Headless Chrome at 390 x 844 on a full copy of the data (its own database; nothing live could be
written). Three records named, each of the four choices used once, every one undone.

Fixed:
- After an answer the page scrolled before the answered card went, so it stopped one record too
  far: the next record was passed over. It now moves once the card is gone, without the slide.
- Undo of "It's not on Discogs" left the cover in Unknown covers. It is taken out again.
- Undo left the chosen name in the box; the next "Name it" did not fill the guess in. It does now.
- "Use this match" was 28 px high and Undo 28 px: now 48 and 44.
- The message after an answer was half the screen wide and wrapped to seven lines.
- The count in "Not named yet (65)" did not move. It does.
- The guess was printed twice on the card; a spare line pushed the box down; a single was
  called a "7" album"; "Changed to" for a record that had no name is now "Named".

Left for pmg, since they change how the screen works: naming with one tap on a match (two now), the
four choices above the matches, hiding the empty picture squares.

Done later that day on pmg's "all defaults": "I don't know" and "not on Discogs" stand above the
matches, on one line once there are any; a match without a picture shows no grey square. Matches that
read the same are one tap with Undo; an ordinary match keeps the first tap for its details, as pmg asked.
A card marked wrong no longer shows the wrong record's price, picture or number, and goes by pmg's name.
