# Notable pressings: foreign, Shiny, Misprint, Promo (2026-12-15)

`cg variants RUN` writes run/variants.json after ranking: for each sure album, the pressings
that pass the opportunity test against its common copy (with country and kind), the ones the
video points to (catalog number or label read), and the promo wording read, if any.
The pages apply it per account (web/variants.py), so a switch acts at once.

**Settings > Pressings.** "Flag valuable foreign pressings" (on by default) and "Home country"
(US by default). On: a pressing from another country that passes the test raises Check
pressing and says where it is from. Off: it is listed under More as a long shot. Ruled out by
the video or by pmg ([[variants.ruled_out]]): never flagged. An answered pressing stays as
answered. Promos, test pressings and acetates never come in through this switch.

**Three states** for Shiny, Misprint and Promo, pmg's words: "if its easily identifiable and
valuable yes, if its confirmed as not the misprint dont flag it, if its ambigious make it
visible that its possible".

| State | When | Alert |
|---|---|---|
| Flagged | the pressing pmg named is one, the video shows the wording (promo), or every pressing left is one | if switched on |
| Possible | still open, and either valuable against the common copy or with a difference Discogs states | never |
| nothing | another pressing is known, or it is neither valuable nor checkable | no |

One alert switch per kind (Settings), all off by default, as Shiny was. One "Variants" view on
a visit and in Finds, hidden when empty.

**A matched catalog number is not proof of a promo.** The first version flagged seven rows
(five records) because the Discogs entry the app matched is a promo. Looking at the film, all
five are ordinary shop copies (Bill Justis, Alley Cat / Green Onions; Kenny Rogers, Tell It All
Brother; Roger Voudouris, Get Used To It; Sonny James, Big Silver Bird; The Serendipity
Singers, Little Brown Jug). Both copies carry the same number. So Promo now needs printed
wording or pmg's choice.

**Not built:** drilled holes, cut corners and timing strips are not detected.

**Catalog numbers shown.** A number no pressing of the album carries was shown as the
record's own ("6" on Franck Pourcel's Only You, read off a tilted sleeve; the number is
F4165). Now another look at the same record within 2 seconds can supply it, else it is shown
as "Number read", not as the record's number. Names and prices do not depend on this.
