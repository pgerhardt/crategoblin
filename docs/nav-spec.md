# crategoblin navigation: build spec
Date 2026-12-13. Reference prototype exists as a clickable mock (not reachable from the box); the text below is the reference.

## Ground rules
- Keep the old crate page (/jobs/{id}/results) working and reachable (a "Crate page (old)" item in the visit's ⋯ menu when a crate is selected) until pmg says it can go.
- Old URLs keep working: /finds?f=…, ?view=crates, ?sort=…, /review?visit=… redirect to the new equivalents.
- Uploads must survive navigation exactly as now (static/nav.js swaps pages in place while a clip is sending). Test after every step.
- All user-facing labels in one module (for example web/words.py), no label strings in templates. One name per thing everywhere, including alert text and Settings. pmg may still tweak names.

## Model
One list of record sightings. The user chooses two things only: where (scope: everything, a visit, a crate) and best by what (view: Value, Demand, Music). Same row and same controls on every list.

## Tabs
Dig · Finds · Review · Visits, in that order. Dig keeps the red dot as its icon and gets a text label and a highlighted state like the others.
- Dig (/): no open visit = Start visit (store found from location, Last visit card); open visit = the Visit screen with the capture block on top. Pushes Visit (from Last visit), Settings.
- Finds (/finds): records list across all visits, only records that clear the current view's bar. Pushes Settings.
- Review (/review): queue across all visits. Pushes Settings.
- Visits (/visits): visit cards, newest first; "Recently deleted (n)" link at the bottom when n &gt; 0. Pushes Visit, Store, Settings.
A gear (Settings) sits at the right of the header on the top screen of every tab, and on the live visit. Remove the "Alert settings" text link.

## Back and trails
- &lt; goes to where the user came from, never a fixed parent link (today every &lt; is a hard-coded href).
- &lt; calls history.back() when the previous entry is an in-app page reached in this session (track depth in sessionStorage); otherwise it falls back to the current tab's top screen, so a cold deep link (push alert, shared URL) gets a sensible fallback.
- Each tab remembers its trail: store the last URL per tab in sessionStorage; tapping another tab opens that tab's last URL; (since 2026-12-15 not Visits and Review: they always open at their start, the list of visits and the latest visit's questions); tapping the current tab goes to its top screen and scrolls to top.
- The highlighted tab is the tab the user is in, not the section the URL belongs to. A visit opened from Dig's Last visit card keeps Dig highlighted and &lt; returns to Dig.
- Changing view, Music chip or crate chip replaces the URL (history.replaceState), it does not push. Back never replays filter taps.
- Restore scroll position on back.

## Visit screen (one template for live and past visits), top to bottom
1. Header: &lt; (not on Dig's live visit), visit name, gear (live only), ⋯.
2. Sub-line: date · N records · "N to review" (link, pushes Review narrowed to this visit) · "visit N here" (link to Store) · "N new" toggle on repeat visits.
3. Live visit only: "Best so far: $45 Title" (opens that record's sheet); LPs | 45s two-way switch; the big "Record Crate N" button; upload queue. The LPs/45s choice belongs to the visit and resets to LPs on every new visit (today's checkbox carries over to the next store).
4. Crate strip: All, Crate 1, Crate 2… horizontally scrolling. Each chip shows record count, or state and a progress bar while sending or working, or "tap to resume" when paused. Tapping a chip filters the list in place; All clears it. Custom crate labels show in the chip.
5. View switch (segmented): Value | Demand | Music, plus Crate order only while a crate is selected.
6. Only under Music, a row of chips: All | Essentials | Top rated | For you.
7. The list: records that clear the view's bar, a divider, then the rest. "To review" records in a collapsed group at the end, as today.
⋯ menu: Rename, Same store as…, Short clips (n), End visit (live), Delete visit. With a crate selected also: Name this crate, Re-run, Re-run as 45s / LPs, Refresh prices, Delete this crate, Crate page (old).
Remove from the visit: the chips Records, Crates, Finds, Good listens, Shiny, Review; the "Sort:" link row; the per-crate "Review these records / unsure only" links.
State lives in the URL: /visits/{vid}?by=value|demand|music|order&amp;music=all|essentials|top|foryou&amp;crate=3&amp;only=new. View, chip and crate changes should not wait on the network: load the visit's records once and filter/sort on the phone, or at least swap only the list.

### Views mapped to what exists
- Value: ranking key `value`; bar = at or above min_tier (Gold by default), not thin market; no row hint; badge FLIP / WANTLIST / set badge / SHINY? as today's badge().
- Demand: key `wanted`; group 1 "On your wantlist" (quest), group 2 "In demand" (mw_hot); row hint "365 want · 120 have"; WANTLIST badge on group 1.
- Music · All: `keeper`, lifted by `foryou` when Discogs is linked; bar = keepers; hint keeper_why; ★ rating.
- Music · Essentials: `keeper`, keepers only, flat; hint keeper_why; ★ rating.
- Music · Top rated: `listen`, flat; hint year · style; ★ rating.
- Music · For you: `foryou`, flat; empty state explains Discogs linking; hint for_you_why; ★ rating.
- Crate order: time in video; no bar, no hint; badge as Value.
One price and at most one badge per row. Shiny has no view or filter of its own: SHINY? stays a badge in Value, and shiny records are listed in the existing "Check pressing" group.
Credit variants (2026-12-14, Woman): a writer credited under another name (A. Smith vs Bernard Webb) is a collector story, not a price tier: it goes in the gem reason or story, never SHINY?. Misprints are their own quiet line on the sheet (web/misprint.py) and never a badge that outranks Wantlist, Check pressing or a gem.

## Finds
Same row, same view switch and Music chips, scope = all visits, only records above the bar. The "where" line is "Store · Crate n". The f= filters go away (f=listen|foryou|wanted|keeper|shiny redirect to the matching view).

## Record sheet
- A record opens as a bottom sheet over whatever list it was tapped in (Visit, Finds, Review, Store). Closing (✕, swipe down, tap outside) returns to the same list, scroll and view. Closing is not Back.
- It has its own URL so alerts and links can open it (for example /visits/{vid}?…#rec=… or /r/{job}/{kind}-{id}); opened cold it shows over its visit, in the Dig tab if that visit is live, otherwise under Visits.
- &lt; &gt; in the sheet step through the list it was opened from ("3 of 8").
- Content order, decision first: cover and names; price, tier, badge; why unsure (if so); Find it (crate, time, neighbours strip); Demand (want / have); Music (rating, why); Listen; then everything else from today's "more" list under "More" (pressing, set, sleeve, seen before, catalog no., match, Discogs link).
- Bottom bar: Right | Wrong | Hold. Wrong reveals the existing correction and "unknown cover" fields.
- Content comes from the existing row macro in results.html; fetch it as a partial.

## Review
- Lives only in the Review tab. A visit links to it by its "to review" count (queue narrowed to that visit, with &lt; back to the visit). No Review chip, no per-crate review links.
- Queue order: money at stake first (price if right, descending).
- Tab badge: number of waiting records that would be at or above min_tier if right, not the full count. No "99+".
- One verdict control everywhere: Right / Wrong / Hold (replaces thumbs on record details and Correct / Incorrect / Hold). Same stored values.

## Other fixes
- Deleted visits: keep the Undo toast; add "Recently deleted" at the bottom of Visits (restore from there).
- Push alert tap: opens the record sheet over its visit; closing leaves the user on the visit.

## Names
Record (tab) -&gt; Dig. Price / Money -&gt; Value. Most wanted / Wanted / WANTED badge -&gt; Demand, badge IN DEMAND. Want list / WANT LIST badge -&gt; Wantlist, badge WANTLIST, group "On your wantlist". Good listens / Good listen / Keepers / For you as chips and sorts -&gt; Music (view) with chips. Keepers -&gt; Essentials. Good listen -&gt; Top rated. For you stays. Check these / "to check" / Unsure only -&gt; To review. Thumbs and Correct / Incorrect / Hold -&gt; Right / Wrong / Hold. Filming order -&gt; Crate order. Unchanged: Finds, Visits, Review, FLIP, SHINY?, Check pressing, tier names. Alert settings use the same names: Gold and up, Wantlist matches, In demand, Shiny pressings, Essentials.

## iPhone app
Same model later in the iOS code (not your job): share the label list with the web app.

## Build order
1. Back and home: Dig as first tab, &lt; that goes back, per-tab trails, gear on every tab, new names.
2. Visit screen: crate strip, view switch, Music chips, ⋯ menu, LPs/45s switch, Best so far; Finds gets the same switch; redirects.
3. Record sheet with &lt; &gt;.
4. Review: order, badge count, Right / Wrong / Hold; Recently deleted.

## Check before calling it done
- Dig -&gt; Last visit -&gt; &lt; lands on Dig.
- Finds -&gt; record -&gt; close: same scroll, same view.
- Start an upload, move through all four tabs and open a record: the upload keeps going.
- Deep link to a record with empty history: &lt; and close both land somewhere sensible.
- Every old URL in flow.py and app.py still resolves.

## Placement notes (from the spec's author, 2026-12-13, for steps 2 to 4)
- Gems is the fifth Music chip (All | Essentials | Top rated | Gems | For you); the chip row scrolls sideways like the crate strip. Under Gems the gem mark is the row's one badge, with "Deep cut" in the hint line (not a second badge) when the record has a story.
- Gem types (names, colours, rules) are being designed separately: the type layer is data ([gems] types in config.toml: key, name, colour, signal); until then every gem shows one neutral mark.
- Favorites is the person's own list, not a ranking: its own route /favorites (old /finds?f=favorites redirects), opened from a heart beside the gear in the Finds header and from the player.
- The player mini-bar sits above the tab bar on every tab; the record sheet and the ⋯ menu cover it, so the sheet's Right / Wrong / Hold bar stays at the bottom edge; lists get bottom padding for it; tapping the bar opens the player as a sheet so closing it never changes the trail.
- "Why it's interesting" goes in the record sheet under the Music line, above Listen, collapsed to two lines with tap to expand, so price and Find it stay on the first screen.

## Review's buttons and the tab bar (2026-12-15)
The iPhone app hides the page's tab bar. Review's Right / Wrong / Hold row stayed 61 px up for it
and covered the links. What keeps clear of the bar now uses `--tabs` (61 px; nav.js sets 0 in the
app). On phones the filters keep to one line and a named card's pictures take the room left, so the
name and both links read in full above the buttons without scrolling: checked on all cards at 390 x 844, at
the app's 714 and 678 (with its Back row) and at Safari's 664.
