# Answers survive a live crate's full video (2026-12-15)

- **Fault.** A live crate has no predictions file of its own (its stills are named in batches under
  live/bNNNN), so `ruled.save` kept nothing and a full run of the arriving video would have replaced
  every answered row. Marks, Bought and favorites were not asked for at all. Two crates had been
  re-run this way (07c3fcdb4236, 76584bc1faf6); neither had an answer. Nothing was lost.
- **Fix.** Kept rows come from the batches and the rows shown; every kind of answer counts; a kept
  still and the video's sighting are paired by picture (clocks differ by up to 0.9 s). Before the swap
  the worker asks again for the answers: if one would lose its row, the old list stays.
- **Check.** All rows of all 33 stored runs are kept (0 lost). On the two real re-runs every live row
  comes back, none twice; one right name the video run had lost (Slow Train Coming) returns.
- `[live] auto_redo = false`: the arriving video no longer starts a run by itself, since rows would
  change under someone reviewing. Re-run on the crate uses it.
- **Ten doubled rows.** The ranking names some records from their title but left "seen, not named" on
  them, so both rows were written. Fixed there and in live.merge (one still, one row).
- **Pictures.** /still gives the phone's own picture when there is no video to cut a frame from.
