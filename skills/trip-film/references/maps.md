# Maps and the closing picture

No positions in the files? Ask the user for the places and write `places.tsv` by hand, with coordinates you are sure of, or
make the film without maps.

1. **Stops.** `tf places <project>` writes `places.tsv` in the order of the trip. Give the stops names as they should stand
   on the map: short, in the spelling used there. Compare with what `shots.tsv` says about the same hours. Coordinates
   help, but do not guess a small place: ask. Phones sometimes keep the position
   of the last place (palms in a winter town): if the picture says otherwise, ask. Delete stops that are only a photo from
   the road. Ten names are plenty. A place the film shows
   and names stays on the map: a way that looks untidy is mended with `how`, not by taking places away.
2. **Homes.** The first and the last stop are often somebody's home. Show them to the user and write `yes` into the
   column `hide`, or put the position of the town centre there instead.
3. **How they moved.** Ask when the places are close together (a walk or a ride of a few kilometres) or the user speaks of
   hiking, a boat or a train. The column `how` says how they came to a place from the one before: empty for roads; `walk`
   also takes tracks and paths, and goes straight where those make a long detour; `straight` is a plain line.
4. **Roads and water.** `tf roads <project>` says which rectangle would be sent to the OpenStreetMap server; with `--yes`, after the user
   agreed, it gets the roads and, for a region up to about 100 km wide, the real coast, lakes
   and rivers, which on the built-in map are very rough there. Without them the route is drawn in straight lines, which is fine too. Flights become arcs
   by themselves.

In the edit list:

| | |
|---|---|
| `map:3` as a clip | full picture, from the place before to place 3: 7 s, a flight to another region 9–10 s |
| `map:all`, `map:2-7` as a clip | the whole way, or this part of it, draws itself: 8–10 s |
| `map=3` in `fx` | a small map in the corner over the first shot of place 3, with the way from the place before |
| `pin=3` in `fx` | the same without a way: only where the place is, together with its caption |

**Not one journey**, but pictures of many days or a portrait of a region? Dates then make the line jump across the map. Put the
rows of `places.tsv` and the chapters into an order that goes round once, from neighbour to neighbour, and use `pin`, not `map`, on the
first shots. Agree on it with the user, because the seasons get mixed.

A full map at the beginning and for a big jump, small ones for other new places, at most one in about 20 seconds. A trip
inside one town needs one map. A small map must show a *way*: when the place before lies so close that the two dots stand side
by side, it only confuses; then a caption is enough. `tf check` remarks on both.

**Closing picture.** `tf stats <project>` prints facts and explains `stats.tsv`. Take 3 to 5 numbers that tell something about
*this* trip (days, kilometres, nights in the mountains, ferries), each label in the right grammatical form. Count only what the
files prove or the user said. The row `stats` stands last in the film, 10 s. The authors of the music and the source
of the map appear there by themselves, in small letters. When others took the pictures, or there are more than two names, add
the row `credits` after it, 6 to 10 s: the same lines on a page of their own, large. In `stats.tsv` write them as `credit`, tab,
`Photos and videos: Name, source, licence`; what stands before the colon becomes a small heading.
