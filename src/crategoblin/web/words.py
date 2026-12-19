"""The pipeline's own progress lines, said in plain words for the progress view."""
from __future__ import annotations

import re

RULES: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^segments so far: (\d+)$"), "Finding records… {0} so far"),
    (re.compile(r"^(\d+) segments\b"), "Found {0} records"),
    (re.compile(r"^ocr: (\d+)/(\d+)$"), "Naming {0} of {1}"),
    (re.compile(r"^ocr: (\d+) crops in"), "Read {0} covers"),
    (re.compile(r"^vlm: (\d+)/(\d+)$"), "Taking a closer look, {0} of {1}"),
    (re.compile(r"^vlm: (\d+) crops,"), "Took a closer look at {0}"),
    (re.compile(r"^claude: (\d+) unnamed crops"), "Checking {0} hard ones"),
    (re.compile(r"^named (\d+)/(\d+) crops"), "Named {0} of {1}"),
    (re.compile(r"^priced (\d+)/(\d+)"), "Pricing {0} of {1}"),
]

START = {"Finding records": "Finding records…", "Naming them": "Naming…",
         "Pricing": "Getting prices…",
         "Cover pictures": "Straightening covers…", "Keepers": "Picking keepers…",
         "Notable pressings": "Checking rare pressings…", "Pressing guides": "Checking rare pressings…",
         "Cover art": "Getting cover art…", "Stills": "Saving stills…"}


def plain(line: str) -> str | None:
    """Plain words for a progress line, or None for lines the user need not see."""
    for pattern, words in RULES:
        m = pattern.match(line.strip())
        if m:
            return words.format(*m.groups())
    return None


# One name per thing, everywhere: tabs, views, chips, badges, groups, alerts, settings.
# Templates and alert text take their labels from here (Jinja global `w`), so a name is
# changed in one place (docs/nav-spec.md, "Names").
W = {
    # tabs
    "dig": "Dig", "finds": "Finds", "review": "Review", "visits": "Visits",
    "record_crate": "Record a crate", "start_visit": "Start a visit", "live_now": "live now",
    # finding a record again (web.place)
    "search": "Search", "search_ph": "Artist, title, song or number",
    "search_hint": "Looks through every record in every crate you filmed.",
    "search_songs": "Has that song",
    "save": "Save", "undo": "Undo", "edit": "Edit", "bought": "Bought", "price_paid": "Price paid (optional)", "mine": "My records",
    "paid": "Paid", "worth": "Worth now",
    "mine_empty": "Nothing yet. Open a record and tap Bought, or add one you own.",
    "mine_add": "Add a record I own", "mine_ph": "Artist, title or catalog number",
    "mine_hint": "A catalog number finds the exact pressing; a name finds the album.",
    "mine_as_typed": "Add it as typed", "mine_day": "Date (optional)",
    "mine_from": "Where from (optional)", "mine_remove": "Remove from My records",
    "mine_discogs": "Also in your Discogs collection",
    "own_this": "You own this", "own_album": "You own this album",
    "worth_note": "Worth is the lowest Discogs asking price, or a price from sales where you "
                  "chose the pressing, as last looked up. With no copy to go by it is what "
                  "Discogs suggests for a copy in very good condition, the lowest counted. Until "
                  "the pressing is settled the cheaper one counts. Unsure names are left out of "
                  "the total.",
    "by_more": "Everything by", "by_none": "Nothing by this artist in your crates.",
    "by_not_here": "Nothing by this artist here.",
    "by_seen": "The name was read on these, but the app is not sure of the record:",
    "by_else": "At other stores", "by_at": "At", "by_here": "At this store",
    "search_near": "Close, but not sure", "spot_front": "In front", "spot_top": "On top",
    "settings": "Settings", "favorites": "Favorites",
    # views (what "best" means) and the Music chips
    "value": "Value", "demand": "Demand", "music": "Music", "order": "Crate order",
    "all": "All", "essentials": "Essentials", "top": "Top rated", "gems": "Gems",
    "foryou": "For you", "gem": "Gem", "deep_cut": "Deep cut",
    # badges and groups
    "b_wantlist": "WANTLIST", "b_demand": "IN DEMAND", "b_flip": "FLIP",
    "b_shiny": "SHINY?", "b_pressing": "PRESSING",
    "b_unsure": "UNSURE", "unsure_match": "unsure match",  # alerts also say ESSENTIALS
    "lm_is": "Label matches this pressing", "lm_of": "of {} compared, label against label",
    "lm_open": "Which pressing: not settled", "lm_list": "{} pressings it could be ›",
    "album_unread": "Album not read", "maybe_album": "maybe the album", "it_is": "It is",
    "divider": "Divider", "nameless": "No name in the picture", "unnamed": "Not named yet", "seen_unnamed": "seen, not named",
    "wantlist": "Wantlist", "on_wantlist": "On your wantlist", "in_demand": "In demand",
    "to_review": "To review", "check_pressing": "Check pressing", "flip": "Flip",
    "shiny": "Shiny",
    "misprint": "Misprint", "promo": "Promo", "picture": "Picture disc",
    "picture_why": "the picture shows artwork on the vinyl itself, and Discogs lists a picture "
                   "disc of this album",
    "possible": "Possible", "variants": "Variants",
    "look_promo": "a white label, or “promotional copy” or “not for sale” on the label or cover",
    "look_misprint": "what is printed wrong on the label or cover",
    "foreign_on": "Flag valuable foreign pressings",
    "foreign_help": "A pressing from another country can raise Check pressing when the video shows "
                    "it is one and it is worth much more than the one from home. Otherwise it is "
                    "listed under More.",
    "home_country": "Home country",
    "number_read": "not one Discogs lists for this album",
    "added": "Added by you: the app missed this one",
    "added_build": "Added from the video frame: the app missed this one, not yet confirmed by you",
    "rv_guess": "The app's guess, read off the cover. Not saved: pick a match or change it.",
    "rv_isit": "Is it this?", "isit_yes": "Yes, it is this", "rv_skip": "Skip", "rv_no_search": "No, search",
    "rv_clear": "Clear the text",
    "rv_not_this": "Not this record",
    "on_label": "On the label",
    "store": "Store",
    "store_unread": "Store note: not read", "sticker": "The sticker this price was read on",
    "rv_app_said": "The app said:",
    "rv_marked_wrong": "Marked wrong. Tell us what it is if you know.",
    "rv_what": "What is it?",
    "rv_find_ph": "Title, artist, catalog number or Discogs link",
    "rv_dunno": "I don't know what it is",
    "rv_dunno_blank": "Leaves this list, with no name and no price.",
    "rv_dunno_why": "Stays marked wrong, with no name and no price.",
    "rv_not_discogs": "It's not on Discogs",
    "rv_as_read": "It's", "rv_as_read_tail": "not on Discogs",
    "rv_not_discogs_why": "Keeps this cover in Unknown covers, to name later and to teach the app what it looks like.",
    "rv_repeat": "Same record as the one before",
    "rv_repeat_why": "The same sleeve seen twice: counted once.",
    "rv_none": "Not a record (between records)",
    "rv_none_why": "A frame mid-flip: left out of the counts.",
    "rv_ruled": {"repeat": "You said: same record as the one before (counted once).",
                 "after": "You said: same record as the one after (counted once).",
                 "discard": "You discarded this picture (left out of the counts).",
                 "none": "You said: not a record (left out of the counts)."},
    "rv_discard": "Discard", "rv_put_back": "Put it back",
    "rv_not_record": "Not a record",  # on every card and sheet: one tap, no Wrong first
    "rv_before": "Before", "rv_after": "After",
    "rv_as_before": "Same as before", "rv_as_after": "Same as after",
    "rv_first": "Nothing: this is the first", "rv_last": "Nothing: this is the last",
    "rv_same_before": "Same as the record before?",
    "rv_just_before": "Just before",
    "rv_seen": "Seen %d times:",
    "rv_use": "Use this match",
    "rv_change_to": "Change to:",
    "rv_held": "Held", "rv_done": "Reviewed", "rv_all": "Every record of this visit",
    "rv_rest": "Everything else", "rv_rest_n": "unsure or not named",
    "rv_rest_why": "Unsure or not named, and nothing here should change what you buy. Answer any you like.",
    "rv_older": "Older visits",
    "six_go": "Six at a time", "six_n": "likely right",
    "six_why": "Likely right. Tap any that is wrong to fix it.",
    "six_back": "Back to the six", "six_none": "No names left to confirm.",
    "rv_none_held": "Nothing held. Hold keeps a record here to look at again.",
    "rv_none_done": "Nothing reviewed yet.",
    "rv_none_unnamed": "Every record here has a name or your answer.",
    "rv_none_waiting": "Nothing to review. A record lands here only if your answer could change what you buy.",
    "step_earlier": "Earlier frame", "step_later": "Later frame",
    "step_hint": "earlier / later",
    # the visit screen
    "crate": "Crate", "best_so_far": "Best so far", "lps": "LPs", "s45": "45s",
    "new": "new", "below_bar": "Below the bar", "more": "More",
    "rename": "Rename", "same_store": "Same store as…", "short_clips": "Short clips",
    "end_visit": "End visit", "visit_ended": "{name}: visit ended", "delete_visit": "Delete visit", "name_crate": "Name this crate",
    "rerun": "Re-run", "rerun_45": "Re-run as 45s", "rerun_lp": "Re-run as LPs",
    "refresh_prices": "Refresh prices", "delete_crate": "Delete this crate",
    "crate_page_old": "Crate page (old)", "play": "Play", "empty": "Nothing here yet.",
    "empty_foryou": "For you needs your Discogs linked (Settings) so it can see your collection.",
    "no_favorites": "No favorites yet: tap the heart in the player while a song plays.",
    "to_review_n": "to review", "visit_n_here": "visit {n} here", "records": "records",
    # one verdict control
    "right": "Right", "wrong": "Wrong", "name_it": "Name it", "hold": "Hold",
    "rv_which_pressing": "Which pressing is it?",
    "rv_which_pressing_why": "Tapping one also says the name is right.",
    "rv_wrong_record": "Wrong record",
    "rv_confirmed": "Confirmed: %s.",
    "rv_note_old": "(written about an earlier picture of this record)",
    # alert settings
    "a_gold": "{tier} and up", "a_wantlist": "Wantlist matches", "a_demand": "In demand",
    "a_shiny": "Shiny pressings", "a_misprint": "Misprints", "a_promo": "Promos",
    "a_essentials": "Essentials",
    "a_pressing": "Check pressing",
}
