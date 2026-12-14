# Regression cases

Records the app once got wrong, kept so no later change gets them wrong again.
`cg cases` runs them all offline (no network, no video) and prints PASS / FAIL per case;
`cg cases --name NAME` also logs the result to eval/scoreboard.md. The test suite runs
them too (tests/test_cases.py).

- `missed-value/`: a dear record shown as cheap (a false negative on value).
- `pressing-link/`: the pressing the video names, its price and its Discogs link.
- `wrong-match/`: the owner's correction of a name.

One TOML file per case: the job id and time (the video stays on the box), what the app
said then, what is true or only suspected (`ruling = "suspected"` or `"confirmed"`), who
said so and when, and `[expect]`, what a run must show now (`field = value`,
`field_min = n`, `field_has = "text"`). Its fixture, eval/fixtures/<id>/, holds the stored
record and the recorded Discogs answers the check reads (people and pictures trimmed), or
for a correction the catalog rows it resolves to (`cases.record` writes one from the
box's cache).

In the app, a record's sheet has "Flag as missed value" under More (with a note);
`cg cases export` writes those flags to data/cases/missed-value.csv to turn into cases.
Low-value records shown as dear (false positives) are not collected here.
