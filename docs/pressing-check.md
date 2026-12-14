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
