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

**Songs as the title.** Discogs titles some releases by a series ("Storytime Favorites In
Song", Cricket C-82) while the label gives the songs. [fixes.songs] names the songs for such a
release; the series shows below. One release so far; a rule for all of them belongs to the
wrong-names work.

**Catalog numbers shown.** A number no pressing of the album carries was shown as the
record's own ("6" on Franck Pourcel's Only You, read off a tilted sleeve; the number is
F4165). Now another look at the same record within 2 seconds can supply it, else it is shown
as "Number read", not as the record's number. Names and prices do not depend on this.

## Sets: which disc, and is the rest there (2026-12-15)

Sets of 45s were numbered for a record changer: the stack's top sides play first, then the
whole stack is turned over. So 2 discs carry sides 1/4 and 2/3, 3 discs 1/6, 2/5 and 3/4: a disc's
two sides add up to 2 x discs + 1. price/sets.py had assumed sides 1/2, 3/4 (right for lettered
LPs), which would have put side 4 on disc 2.

A label that prints both numbers of one set ("2-182" and "F3-182") says which disc it is and,
from a back side, how many there are, whatever Discogs lists (`coupled`). Other discs of that
number in the same visit are linked. The sheet says "Disc 2 of 2 · set complete: both discs seen
in this visit" or "Disc 2 of 3 · set incomplete. Missing: disc 1, disc 3.", with a link to each
companion. Nothing is said about the box or folder: the app cannot tell whether it was filmed.

Cases: Tzipine, Tango, Capitol EBF-182 (IMG_5964 0:13, disc 2; IMG_5965 1:02, disc 1), complete;
Luis Oliveira, Capitol 2-567 (IMG_5966 0:07), disc 2 of 3, incomplete.

Discogs has no EBF-182 entry (searched EBF-182, EBF 182, EBF182, 1-182, 2-182, F3-182, F4-182 and
the artist with the title). It has the album as H-182 (10-inch), CC-147 (78s), F-550 (7-inch set) and
LC 6629 (UK), master 1197536.
