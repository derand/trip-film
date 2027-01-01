# Getting ready

`python3 scripts/tf.py doctor` lists what is missing. It installs nothing, and neither do you before the user said yes.
Explain the ways below in a sentence or two each, recommend one, and wait.

## A. Docker

Recommend it when Docker is there (`docker info` works). Everything stays in one image, nothing else on the computer
changes, and `docker image rm trip-film` removes it. In the folder of the skill:

    docker build -t trip-film docker      # or: podman build …
    docker/tf.sh doctor

The build downloads some hundred megabytes. Afterwards only `roads --yes` and `findmusic --yes` can reach the network.
Give Docker at least 4 GB of memory, better 8 GB for the film in 1080p. Podman works the same way and is taken when
there is no Docker.

## B. Directly on the computer

- **ffmpeg 7 or newer.** macOS with Homebrew: `brew install ffmpeg` (on an Intel Mac this can build for hours: prefer
  Docker). Linux: the package of the distribution if `ffmpeg -version` says 7 or more, otherwise Docker. A binary in
  another place is used through `TF_FFMPEG` and `TF_FFPROBE`.
- **Two Python packages**, in an environment of their own, never into the system:

      python3 -m venv ~/.local/share/trip-film/venv
      ~/.local/share/trip-film/venv/bin/pip install "numpy>=1.26,<3" "Pillow>=10,<13"

  Then `tf` is `~/.local/share/trip-film/venv/bin/python scripts/tf.py`.

## When something goes wrong

- *Podman or Docker works in the user's terminal but not for you*: your own tool runs commands in a sandbox. Say so, and
  ask the user to allow `docker/tf.sh` outside of it; do not work around it.
- *Python is too old*: often a newer one is there under another name, `python3.12` for example.
- *Docker does not answer*: ask the user to start Docker Desktop and to leave it running until the film is done.
- *out of memory*: give Docker more memory, or `render --jobs 1`.
- *a folder cannot be read* on macOS: the user must allow the terminal (or Docker) to see it in the system settings.
- *the photos are only in iCloud or Google Photos*: they must be on this computer, in full size. The user exports
  them; do not log in anywhere for them.
- *files that cannot be read*: `scan` and `prep` list them, the film works without them. Tell the user which ones.
