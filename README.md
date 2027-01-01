# trip-film

*[Українською](README.uk.md)*

> **Under development.** The parts below that are marked as working do work, but there is no skill file for agents yet,
> so you cannot simply ask for a film today.

A skill for coding agents (Claude Code, Codex, Cursor, OpenCode) that turns a folder of travel photos and videos into a
finished film. You say:

> Using the trip-film skill, make me a full film from the photos and videos in the folder …

and the agent goes through the whole way with you: it looks at the material, proposes a story, makes a draft, changes it
as you ask in plain words ("the second beach is too long"), and renders the film in 1080p. You do not need to know
video editing or the terminal.

## What is ready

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
| `SKILL.md`, the instructions for agents | planned |
| Voice-over | later |

macOS and Linux. Windows is not supported yet.

## Your files stay yours

- Photos and videos are only read, never changed. Everything new goes into a separate project folder.
- All processing happens on your computer. The agent does look at small copies of your pictures, so these go to
  the company whose model it uses.
- Real roads on the maps come from an OpenStreetMap server. The agent asks you first; only the corners of the region are
  sent, rounded to about 10 km. Without roads the route is drawn in straight lines.
- Files you exclude are never opened by any step, and so never shown to the agent.
- Location and other private tags are not copied into the film.

## Trying it now

For the curious; you need Docker. The build downloads a base image and packages, after that only `tf roads --yes` (real
roads for the maps) uses the network.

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
