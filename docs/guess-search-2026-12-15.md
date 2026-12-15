# Three measurements, 2026-12-15 morning (A built the same morning; B and C not)

## A softer search for "Name it"
31 of the 56 guesses on the waiting "Not named yet" rows fit no catalog entry as a whole. By eye and
catalog, 19 of those 31 records are in the catalog. Today's fallback (3 by title, 3 by artist) shows
the right one for 10. Causes: every word must match (one misread word: Residency / Presidency), the
label is read as the artist (Longines, Bowmar), songs on a multi-song 45 are not searched, and the
catalog number read off the label is not used.

Trial: title words with one allowed to miss, artist words also looked up as label, 45 sides, catalog
number, then a score. Alone 15 of 19 (tuned on these 19). On 31 other readings with a confirmed
answer, not used for tuning, where the whole guess finds nothing: today 14 shown (12 first); trial 24
(22 first); trial's first 4 plus today's 3 by title 27, none lost. Slowest 0.63 s. Where the whole
guess does find something (79 readings) today's search shows the right one for 66 and the trial alone
for 62: keep today's there.

Built as that mix (web/closest.py, [name_search] in config.toml) and used only when nothing fits the
whole guess. `eval/name-search.csv` holds both lists (31 readings of 27 records, and the 19);
tests/test_closest.py checks them on the real catalog: 27 of 31, none of the 14 lost, 15 of 19.

## Crystal Gayle "When I Dream" (IMG_5974 0:34), named "Crystal"
One word was read. "The second reader must see the word too" also drops Jermaine, Petra and Marches.
A limit on how many acts share the word (Crystal 584, next Petra 235) catches only this row: one
example, not a rule. No change proposed to naming.

## A second picture for unnamed LP views
Sure names only, frame inside the view, not a record already listed within 4 s, no frame disagreeing.
Fresh and older stills the same: Eddy Arnold My World (right), Tennessee Ernie Ford Nearer The Cross
(right), Karl Scheit (right recording, wrong edition: r29032828, pmg confirmed m543303). Without those
limits it also gives 3 (fresh) and 4 (older) names that belong to a neighbour or are doubtful.
