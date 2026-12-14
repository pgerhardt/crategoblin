# Browser checks (headless Chrome, no extra packages)

Run against a test instance, never the live app: copy jobs.db (sqlite backup) into a
scratch data dir, link the job folders, and serve the branch with [web] data_dir pointed
there and lan_port 8898. `phone.py` fails every non-GET request except to :8898, so a walk
of the live app saves nothing.

- `python3 tools/browser/taps.py <test jobs.db>`: taps a pressing choice on a Review card
  (phone and desktop widths) and on the record sheet; prints the marks and ratings before,
  after and after Undo.
- `python3 tools/browser/cards.py <test jobs.db>`: every button on a Review card does what
  it says (Right, Hold, Wrong and the choices under it, a pressing choice, Undo, the frame
  stepper), checked against the card, the toast and the database. Copy jobs.db afresh
  before each run.
