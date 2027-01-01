#!/bin/sh
# tf.py inside the container, for systems without ffmpeg and Python packages. Same arguments as tf.py.
# Build once: docker build -t trip-film <this folder>. Podman works too: it is taken when there is no docker.
# The media folder is mounted read-only. There is no network, except for "roads --yes" (a map server) and "findmusic --yes".
set -eu
here=$(cd "$(dirname "$0")/.." && pwd -P)
engine=${TF_ENGINE:-}
if [ -z "$engine" ]; then  # "docker" may be another name of podman, with a remark on every call
  case $(docker --version 2>/dev/null) in ""|*podman*) engine=podman ;; *) engine=docker ;; esac
fi
full() { mkdir -p "$1" && (cd "$1" && pwd -P); }
cmd=${1:-}
media= project= net=none
case $cmd in
  init) [ $# -ge 3 ] || { echo "init <media folder> <project>" >&2; exit 2; }
        media=$(cd "$2" && pwd -P); project=$(full "$3"); shift 3; set -- init "$media" "$project" "$@" ;;
  doctor) if [ $# -ge 2 ] && [ -d "$2" ]; then project=$(cd "$2" && pwd -P); shift 2; set -- doctor "$project" "$@"; fi ;;
  scan|exclude|prep|look|horizon|places|roads|stats|check|music|findmusic|render|review|verify|set|tidy|status)
        [ $# -ge 2 ] || { echo "$cmd <project>" >&2; exit 2; }
        project=$(cd "$2" && pwd -P); shift 2; set -- "$cmd" "$project" "$@"
        media=$(sed -n 's/^ *"media": "\(.*\)",*$/\1/p' "$project/project.json") ;;
esac
case $cmd in roads|findmusic) case " $* " in *" --yes "*) net=bridge ;; esac ;; esac
user="--user $(id -u):$(id -g)"
case $engine in *podman) user="$user --userns=keep-id" ;; esac
# SELinux would hide the folders; marking them with labels instead would change the media folder
[ "$(getenforce 2>/dev/null || true)" = Enforcing ] && user="$user --security-opt label=disable"
if ! "$engine" image inspect trip-film >/dev/null 2>&1; then
  if "$engine" info >/dev/null 2>&1; then echo "the image is missing; after the user agreed: $engine build -t trip-film $here/docker" >&2
  else echo "$engine is not there or not running" >&2; fi
  exit 3
fi
# shellcheck disable=SC2086
exec "$engine" run --rm --init --network "$net" --cap-drop ALL --read-only --tmpfs /tmp:mode=1777,size=2g $user \
  -e HOME=/tmp -e TZ="${TZ:-$(readlink /etc/localtime 2>/dev/null | sed 's|.*zoneinfo/||')}" \
  -v "$here:/skill:ro" ${media:+-v "$media:$media:ro"} ${project:+-v "$project:$project"} trip-film "$@"
