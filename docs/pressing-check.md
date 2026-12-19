# Pressing Check (spec, approved stages 0 and 1, 2026-12-14)

pmg's direction (2026-12-14, in their words): "I'd make "Album identified, pressing unknown"
a first-class state in Crategoblin. Right now, the $11 headline makes a collector mentally
dismiss the record before they discover why it might be worth pulling." "Remove the single
headline price until the pressing is identified. Give both plausible editions equal
visibility." "Prioritize actual sales... Show both, clearly distinguished." "Replace the
guessing buttons with guided identification. Ask what the collector can physically
observe." "Make Hold meaningful. Save the record for verification while preserving its
crate location and both possible valuations." "Most importantly, I'd rank unresolved
records with significant potential higher in Finds, even when the cheapest pressing is
inexpensive." "An expensive listing alone shouldn't trigger a high-value alert."

It answers two questions independently: is this record worth investigating, and what is
the easiest way to tell which pressing it is. pmg approved stages 0 and 1 ("Yes",
05:13Z). Stages 2 and later (guided photo steps, runout reading) are not approved.

## Stage 0

A write-up on the answer-key albums: how many have a sought-after edition, and which
recorded fields separate it from the common ones (label, catalog number, country, year,
format text, barcode, runout). See docs/pressing-check-stage0.md.

## Stage 1

- **Opportunity** per album, from: the sold-based price gap between editions (Discogs price
  suggestions), wants against copies for sale, scarcity, the want gap between editions, and
  whether the valuable edition is still plausible for what was seen. One expensive listing
  alone never triggers. All numbers in config.toml ([pressing]).
- **Two dimensions**, opportunity x confidence:

  |                  | pressing unknown                          | pressing confirmed      |
  |------------------|-------------------------------------------|-------------------------|
  | high opportunity | "Check pressing", both editions, no price | a high-value find       |
  | low opportunity  | one approximate price, "multiple pressings" | its price             |

  No market data: "Value unknown".
- An unknown + high row has **no headline price and no tier colour**: each edition is named
  with equal weight ("Check pressing · 1974 original $222 / 2014 reissue $11 sold-based").
  The sheet has a table Pressing | Sold-based | For sale | Want, then the edition choices
  and Hold. Price suggestions are always called "sold-based", never "recent sale"; asking
  prices are labelled as asking. One condition grade gives the sold-based figure, named
  ([pressing] sold_grade = "VG", thrift finds).
- The edition choices are built from what differs between the editions in the recorded
  data (Logos: "Audio House" / "Out-Sider OSR025" / "Can't tell yet" = Hold). Choosing an
  edition confirms that release: its price and its for-sale link follow.
- **Ranking**: an unknown + high row ranks by the sought-after edition's sold-based value; a
  price backed only by a lone asking listing ranks below a backed price.
  `upside_rank_weight` is removed.
- **Hold** list per visit: crate, time, neighbours and both values for each held record.
- The pressing alert names both editions, behind the existing Check pressing switch.
- An unsure name is marked UNSURE, never a pressing prompt.

Acceptance: Logos (master 753633) is unknown + high with no $11 headline, triggers without
the $200 ask, and is in its visit's top finds; tapping "Audio House" confirms the 1974
release with its price and link. A record whose editions all sit in one tier shows one
price and no prompt. A dear edition with a lone high listing and few wants is not flagged.
Pressings confirmed by a cover or label read still confirm as today.

## Long shots and fewer calls (2026-12-14)

- A pressing from outside [pressing] home_countries (US), or a Promo / Test Pressing / White
  Label / Misprint / Acetate copy, is a long shot: it never by itself makes a row
  "investigate"; it is listed under More ("Long shots"). The video makes it a real candidate
  by reading its country or a promo mark; label and catalog-number reads still pin through
  identify. False positive that drove it: Peter & Gordon "Woman" ("$47 or $6" from a UK
  Columbia promo). Replay: 3 rows left investigate, Logos unchanged.
- Editions whose wants can never pass the demand test (fewer than demand_min wants and not
  want_gap_min more than the common copies) are not priced: identical output, about 15% fewer
  requests.
- A Right verdict with a picked release pins that pressing (web/fixes.py), dropping the
  check's guesses.
- Open, unchanged: the scarce original's own reissue is never priced as its comparison base
  (only the album's common copies are).

## Stage 2: guided checks (2026-12-19)

pmg, 2026-12-19: "please just keep working through the queue" (the queue's first item).
Tap and type only, no photos. On an open Check pressing row the sheet offers "Check which
pressing it is, step by step" (price/guide.py, [pressing] guide_*, [web] pressing_guide):

- The pool: the album's vinyl pressings a home-country bin holds (no promos, test pressings,
  other countries), plus the two editions shown. The sought-after edition is the upside
  pressing and its twins (same label, catalog number and country, within 2 years) whose own
  sold-based figure is at least half of it; a twin without one is not counted.
- Checks, cheapest first: label name on the cover, Mono/Stereo, catalog number (spine or back,
  typed or tapped), where it was made, a barcode, the label colour on the disc, the vinyl
  colour, the runout (typed, matched to the runouts Discogs records). Each step asks the check
  that settles the most copies owned per unit of effort; "Can't see it" skips to the next.
- It ends as soon as no sought-after pressing remains, or all that remain are it (or 90% of
  the copies owned that look the same, "almost surely"), or nothing visible tells them apart
  (Hold). The end confirms through the same pressing mark as the edition buttons.
- Built when a crate is priced, and by `cg guides RUN...` for finished crates; cached per
  album and sought-after edition in data/guides/.

On the 7 open rows of 2026-12-19: Logos ends at the cover's label (Audio House); The In Crowd
at the label then the catalog number (Chess CRL 4511); Petra at the label (A&M); Ella's Cole
Porter Song Book at the catalog number, then the runout (MG V-4001-2 has five priced twins);
The Diamonds at label, country, catalog number and the disc's label colour (blue: almost surely
the $30 US mono, as pmg read on 2026-12-15); Ry Cooder and This Is Clarence Carter come down to
the runout. Undo: [web] pressing_guide = false.

### On demand, and your own tells (2026-12-19)

The coordinator, 2026-12-19: no record was waiting on a pressing check, so the guide could not
be seen. Now any album the crate's notable-pressings step found a dearer pressing for gets a
quiet "Check which pressing it is" on its sheet (r.guide_any): the same guide, telling the
dearest plain pressing (a promo only when nothing else is dearer) from its common copy, marking
by release id. When nothing in Discogs' data tells them apart it says so plainly. Either way
the owner can keep their own tell for the album (data/guides/tells.json, per album, keyed by a
hash of the owner, never the name): pmg's blue Verve label tip for Cruising With Ruben & The
Jets (Dec 17) is the first. Guides are built by a worker stage after Notable pressings
("Pressing guides", `cg guides`), no longer at pricing time.
