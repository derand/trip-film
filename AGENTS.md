# Working on this repository

trip-film is a skill for coding agents: it turns a folder of travel photos and videos into a film. This file is for
people and agents who change the repository. How to *make a film* is in `skills/trip-film/SKILL.md`.

- `skills/trip-film/` must work when copied alone to any skills folder. Nothing in it may refer to files outside it.
- `scripts/tf.py` is the only command an agent runs. Steps live in `scripts/tflib/`, one module per step.
- Python 3.10+, standard library, numpy and Pillow; ffmpeg 7+. Discuss before adding a dependency.
- Media files are only read. A step writes only inside the project, whole files or nothing, and can be repeated.
- An excluded file is never opened. Every step that shows or sends pictures must respect it; there are tests for this.
- Nothing is installed or sent over the network without the user knowing.
- Error messages say what the user can do. The user does not know the terminal; the agent talks for the tool.
- No personal data in code, tests, examples or commit messages. Test media are generated.

Tests (from the repository root; about two minutes, or one when the classes run side by side):

    docker build -t trip-film skills/trip-film/docker
    docker run --rm --network none -v "$PWD:/repo:ro" -w /repo/tests --entrypoint python trip-film -m unittest -v
    docker run --rm --network none -v "$PWD:/repo:ro" -w /repo/tests --entrypoint python trip-film -m unittest test_film.Film

or `python -m unittest discover -s tests -v` when ffmpeg 7+, numpy and Pillow are installed.
