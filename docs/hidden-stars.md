# Hidden stars (Star garnet gems)

A famous artist behind another name on someone else's record. pmg, 2026-12-15 03:52Z, on five
proposed hits: "Probably but I have no clue who those people are except for John denver". So the
hits are gems, and every one says who the star is.

## Star or Hidden star (pmg, 2026-12-15)

- **Star**: a famous person openly credited, under their own name, on somebody else's record
  (Kenny Burrell playing on a Maria Muldaur album).
- **Hidden star** (Star garnet): a pseudonym, an alias, a real name nobody knows, or no credit at
  all (McCartney as "A. Smith"; Floyd Cramer's piano marked "Uncredited").

Not either: a label's staff producer, or a member on their own band's record. The records marked
below stay Hidden stars. The candidates for both, for pmg to rule on one by one, are in
docs/star-candidates.md; no rule shows either by itself.

## Marked ([[gems.rulings]], cases in eval/cases/gem)

| Record | Credit, checked on the most-owned pressing |
|---|---|
| Peter & Gordon, Woman | Paul McCartney as "A. Smith" |
| DeFranco Family, Save The Last Dance For Me | Dr. John as "M. Rebennack", B3 "Poor Boy" |
| Jack Greene, All The Time | Johnny Paycheck as "Donny Young", B3 "Touch My Heart" |
| Percy Faith, Themes For Young Lovers | Paul Mauriat, Franck Pourcel as "Del Roma", "J.W. Stole", A1 "I Will Follow You" |
| The Happenings, I Got Rhythm | The Tokens as "Margo-Margo-Medress-Siegel", B "You're In A Bad Way" |

Added 2026-12-15 16:35Z (pmg: "all defaults"):

| Record | Kind | Credit |
|---|---|---|
| Ray Price, Talk To Your Heart | Hidden star | Floyd Cramer, piano, marked "Uncredited" |
| Kingston Trio, ...From The Hungry i | Hidden star | The Weavers as "Paul Campbell", "Wimoweh" |
| Mitch Miller, Folk Songs Sing Along With Mitch | Hidden star | The Weavers as "Paul Campbell", "Aunt Rhody" |
| Kingston Trio, The Last Month Of The Year | Hidden star | The Weavers as "Paul Campbell", "We Wish You A Merry Christmas" |
| Barbra Streisand, Woman In Love | Star | Barry Gibb co-wrote and produced it |
| Donovan, Barabajagal | Star | Jeff Beck and his group on "Barabajagal" and "Trudi" |
| Frank Sinatra, (How Little It Matters) How Little We Know | Star | Nelson Riddle's orchestra |
| Christopher Parkening, Romanza | Star | Andres Segovia transcribed "Andante Cantabile" |

A Star is its own gem type (signal "star"). A who-is line pmg saw in the list can be given with the
ruling (people[].line); it is used as written where web/who.py has no checked line.

**Not marked: Peter, Paul & Mary, I Dig Rock And Roll Music.** John Denver's credit is for "For
Baby (For Bobbie)", the B-side of the Spanish single only (release 3666740). The US, Canadian and
German singles have "The Great Mandella" there, and the crate's title and number (7067) are theirs.
The first scan looked at every pressing of an album; the rule now looks at the pressing most
people own.

## Who they are (web/who.py)

Discogs profile and Wikipedia page → the local model writes three lines → any name, title or
number not in those facts drops the line → Haiku checks the rest → the first that passes is kept in
data/stories/who/<artist id>.json. About $0.0005 an artist. Nothing is shown unchecked.

## The automatic rule (price/stars.py): built, OFF ([gems.stars] auto)

Flags a track's writer when the name is an alias of another artist, that artist is not the act and
is not named in plain sight, and has at least 420 vinyl releases in the catalog.

Over the sure records of all crates: the five above and one more, The Monkees, More Of The
Monkees (The Tokens wrote "Laugh"). Nothing else.

- The margin is thin: The Tokens have 426; below the line come Leadbelly 412 (the act's real name,
  Huddie Ledbetter), Manuel 369 (an arranger's own act), Rusty Draper 325, Dave "Baby" Cortez 281
  and The Weavers 230.
- Owners of the artist's most-owned record was tried instead and is worse: Franck Pourcel 1,254 is
  under The Weavers 1,981 and Leadbelly 3,917, and short names match other artists.
- A star credited under their own name (a Bacharach song on an easy-listening LP) is not flagged.
