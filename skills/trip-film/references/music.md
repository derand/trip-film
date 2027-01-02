# Music

Start with the user's taste: calm or lively, with drums or without, something of the country? One track for every two or
three minutes is enough, and a change belongs to a new chapter.

**Their own files** go into `<project>/music`. For a film that stays in the family that is fine. Say once that YouTube and
others may block or mute a film with music from records.

**Free music.** `tf findmusic <project> "mandolin, calm guitar"`: instruments, moods and styles in English. Each part between
commas is searched by itself, and single plain words find most. The command says what would be sent; after the user's
yes run it with `--yes`. Show them three to five tracks with their pages and what the catalogue says; you have not heard
them. Music marked `SINGING` seldom fits under a film. Then `--get 2,5`, and again `--yes` after their yes.

Nothing suitable? The user can pick a track on a website they like and put the file into the music folder. Ask for the
page and read the licence there. Good are CC BY, CC0 and music the user has the right to use. NC, ND and SA do not go
with a film that will be published.

**The plan.** Without one, `tf music <project>` lists the tracks and chapters and explains `music.tsv`:

```
from	track	start	seam	credit
	First.mp3			Music: Author – Title, CC BY 4.0
Pico do Arieiro	Second.mp3			Music: Another – Title, CC BY 3.0
Cape Girão	First.mp3	end		Music: Author – Title, CC BY 4.0
```

The first row starts with the film. `end` takes the last part of a track: good for the finish. Every CC BY track needs its
`credit`, in the language of the film; it appears on the closing picture.

With a plan, the same command says where the tracks were cut. Cuts keep the beat and the harmony as far as that can be
calculated, and only the user can hear the result: ask them to listen to these times in the draft. Does it say
`WEAK JOIN`? Then do not show the draft yet, this track will not do for this length: follow the advice there. If a cut is heard, try
another `seam` (2, 3 …), a `start` some seconds later, or a slightly longer or shorter chapter. If the mood is wrong, change
the track.

**Level.** The music lies under the sounds of the place. Only when the user asks: `render --music-level 0.4` for softer,
`0.7` for louder (normal is 0.56), and then on every later render too.
