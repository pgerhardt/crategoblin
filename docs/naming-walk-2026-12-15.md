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
