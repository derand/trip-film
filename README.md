# trip-film

*[Українською](README.uk.md)*

> **Early version.** Every step works, but few people and few agents have tried it yet. Reports are welcome.

A skill for coding agents (Claude Code, Codex, Cursor, OpenCode) that turns a folder of travel photos and videos into a
finished film. You say:

> Using the trip-film skill, make me a full film from the photos and videos in the folder …

and the agent goes through the whole way with you: it looks at the material, proposes a story, makes a draft, changes it
as you ask in plain words ("the second beach is too long"), and renders the film in 1080p. You do not need to know
video editing or the terminal.

## Installing

Say this to your agent:

> Install the skill trip-film from https://github.com/derand/trip-film: put its folder skills/trip-film where you keep
> your skills, then tell me what else is needed.

By hand: copy `skills/trip-film` to `~/.claude/skills/` (Claude Code) or `~/.agents/skills/` (Codex, Cursor, OpenCode).
The skill needs ffmpeg 7 and two Python packages, or Docker; the agent explains both ways and installs nothing without
your yes. The model must be able to look at pictures; the skill tests that before it starts.
How four models did with the same folder, with prices and times: [models_comparison.md](models_comparison.md).

Then ask for a film. Good to say at once: the folder, how long the film should be, who was there, and what nobody may see.
You will be asked about the story and the music, get a small draft, and can change it as often as you like:

> At 1:20 it drags. Put the lighthouse earlier, and no music while the children sing.

## What it can do

| | |
|---|---|
| Reading photos, videos, panoramas, HDR and iPhone live photos | works |
| Contact sheets, on which the agent looks at everything | works |
| Edit list, drafts, the final film: moves over photos, level horizons in panoramas, collages, transitions, captions, colour, music under the original sound | works |
| Automatic check of the result: lost frames, black or frozen picture, silence, loudness | works |
| Animated maps: flights, the route along real roads, a small map in the corner | works; tried on an island country, a city and Tuscany |
| Closing picture: the route and the numbers of the trip | works |
| Fitting music: a track for each part of the film, cut or repeated in time with the beat and the harmony, equal loudness, credits on the closing picture | works |
| Finding free music (CC BY, CC0) in open catalogues, after the user agreed | works |
| Voice-over | later |

macOS and Linux. Windows is not supported yet.

## Your files stay yours

- Photos and videos are only read, never changed. Everything new goes into a separate project folder.
- All processing happens on your computer. The agent does look at small copies of your pictures, so these go to
  the company whose model it uses.
- Real roads, rivers and lakes on the maps come from an OpenStreetMap server. The agent asks you first; only the corners of the region are
  sent, rounded to about 10 km. Without roads the route is drawn in straight lines.
- Free music is searched in open catalogues only if you want it; they get the search words and nothing about the film.
- Files you exclude are never opened by any step, and so never shown to the agent.
- Location and other private tags are not copied into the film.

## Without an agent

Everything is one command, which also works by hand. With Docker:

    docker build -t trip-film skills/trip-film/docker
    alias tf="$PWD/skills/trip-film/docker/tf.sh"
    tf init ~/Pictures/my-trip ~/Movies/my-trip-film --title "My trip"
    tf prep ~/Movies/my-trip-film
    tf status ~/Movies/my-trip-film      # says what comes next
    tf --help

Without Docker: Python 3.10+, numpy, Pillow and ffmpeg 7+, then `python skills/trip-film/scripts/tf.py doctor` tells what
is missing.

## Licence

MIT, see [LICENSE](LICENSE). Parts by others are listed in [THIRD_PARTY.md](THIRD_PARTY.md).
