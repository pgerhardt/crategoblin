# The weekly answer-key check (cg keyweek, 2026-12-19)

`cg keyweek` scores every answer key in eval/truth on the app's latest finished upload of its
video (the pipeline's own rows, before anyone's fixes), keeps each row's outcome (right, wrong,
unnamed, missed, excluded) in data/keyweek/<date>.json, and lists each row that got worse than
the last run: right to wrong, unnamed or missed; wrong or unnamed to missed. The list is also in
data/keyweek/latest.txt. Exit 1 when a row got worse.

It reads only: jobs.db (read-only), ranked.json, the keys. It changes no row and no key.

Weekly: the nightly price refresh (`cg refresh`, the existing user timer) runs it on the night
given by [refresh] keyweek_day ("Sun"). No timer of its own.
