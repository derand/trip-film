# The edit list, and what makes it good

## Format

`edl.tsv` in the project: separated by tabs, the header line, then one row per shot in the order of the film.

| Column | |
|---|---|
| `clip` | a file as in `shots.tsv`; or `map:all`, `map:2-7`, `map:3`; `stats` or `credits` (see [maps.md](maps.md)) |
| `start`, `end` | seconds in the clip. For a photo, map or stats: 0 and the seconds on the screen |
| `chapter` | a new name starts a new chapter; empty: the same as above |
| `note` | for you: what is on it |
| `sound` | the clip's own sound, 0 to 1. Empty: softly under the music. 0.6 and more: the music steps back for it |
| `transition` | into this shot. Empty: cross-fade. `black`: through black. Others: `tf transitions`, as `name:seconds` or `name@easing` |
| `caption` | title, or title and subtitle separated by a vertical bar |
| `fx` | several are separated by `;` |

Possible in `fx`:

- `zoom=0.3,0.6,1.5` photo: move towards this point (0..1 of width and height), at most so much closer
- `horizon=0.1,0.52|0.9,0.58` panorama: points on the horizon, which becomes straight and level
- `map=3` a small map in the corner, the way to place 3: for the first shot there, 6 s or longer
- `pin=3` a small map that only shows where place 3 is, for as long as the caption: for the first shot of a place, 5 s or longer
- `collage=b.jpg|c.jpg` one or two more photos on the same screen; `split=0.6` is the share of the first of two,
  `at=0.4,0.3,1.2` what the first one is cropped around and how much closer
- `rotl`, `rotr` turn a video that was filmed sideways
- `x1.5` a video faster or slower, 0.25 to 4; people look comical in it

Example, with tabs between the columns:

```
clip	start	end	chapter	note	sound	transition	caption	fx
map:2	0	9	Funchal	the flight				
phone/IMG_1.JPG	0	6		harbour in the evening			Funchal|4 May	
phone/IMG_7.MOV	3	11		waves on rocks	0.5			
drone/DJI_2.MP4	41	47	Pico do Arieiro	over the ridges		black	Pico do Arieiro|6 May	map=3
stats	0	10	End			black	Madeira|May 2023	
```

## The story

- One line of time, from leaving to the last look back. A chapter is a place or a day. Do not jump between places.
- Open with the best promise, not with packing: a map, then a strong picture with the title. End calmly: a last look,
  then the `stats` picture.
- A chapter needs a beginning (where are we: a wide view and a caption), something that happens, and a detail. A place
  with two weak shots is no chapter: make it part of the next one or leave it out.
- Places with different names on the map stay apart in the film too. When a chapter goes from one to the next (an observatory,
  then a school), the first shot of the next place gets its own caption, and all shots of a place stand together;
  otherwise the viewer takes the two for one place. A small map is not needed for that, see [maps.md](maps.md).
- People make it *their* film. Find everybody who was along, show them in several places, and choose pictures they
  would like of themselves.
- A film is good because of what is left out. Take scores 4 and 5 first, 3 only to tell the story,
  and of a long shot the seconds that won on the sheets `best-NN`. Too long? Remove
  whole shots, not a second everywhere.
- The column `calm` of `shots.tsv` names the steady seconds of a video: stay inside them. A lively moment (an animal, a wave,
  a laugh) may break this rule and keep its own sound.
- The column `sound` names seconds with a `voice`, something `loud` or `wind`. You cannot hear, and no words are
  recognised, so it is a hint: a voice (also an animal or music) often marks the best seconds of a handheld clip. Look at
  the pictures there. The user speaks of a moment ("the goat I say hello to")? Find it yourself and do not ask for the second:
  compare every voice of that clip with the picture at that second, and say which one you took. Where a row keeps its sound, begin before the phrase. After its last word the picture stays for
  0.7 s or more, and only then the change begins, so the row ends about 2 s after the voice; `check` counts it and warns. Do not keep the sound of wind or of a sudden loud moment. Ask the user to listen to these rows: what
  was said may be private or unpleasant.

## Rhythm

- Photo 4–6 s, panorama 8–10 s (the picture travels along it), video 5–10 s, collage 6–7 s, map 7–10 s. Vary them.
- A long view from a drone gets dull: take two to four pieces of 5–6 s from different parts of the flight.
- Never two nearly equal pictures in a row or in one collage. A photo and a video of the same view: take the better one.
- Mix near and far, still and moving.
- Two upright photos make a good collage; one alone stands between blurred edges.
- Cross-fade (an empty `transition`) is the normal case; `dissolve` is something else, it falls into grains. Use
  `black` only for a new chapter, special transitions two or three times in a film when the place changes.
- A panorama with a slanting or wavy horizon: `tf horizon <project> <photo>` makes a picture with a ruler. Read some points
  off the horizon, run it again with them, and use them when the line is straight.

## Captions

- At the first shot of a place: its name as people there write it, and the date below. Not on every shot. If a place
  lies in another country than the rest of the trip, add the country.
- No feelings and no jokes that are not the user's.

## Sound

Waves, bells, birds and the voices of those who travelled bring a film to life: 0.4–0.6, or 0.9 when somebody says
something worth hearing. Wind, traffic and strangers talking: 0. You cannot hear which it is. Decide from the picture,
and ask the user about clips in which people talk.

## Settings

`tf set <project> grade=balanced` (or `nostalgic`, `vivid`, `none`), `title=…`, `minutes=…`, and `font=<file>` when the caption
font lacks letters of the language; `check` says so.
