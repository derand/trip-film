#!/usr/bin/env python3
"""trip-film: one command for every step of making a film from a folder of photos and videos.

  tf.py doctor [<project>]                 check ffmpeg, Python packages and disk space (installs nothing)
  tf.py init <media folder> <project>      start a project next to the media, never inside it
  tf.py scan <project>                     what is in the folder: days, counts, places on the map, problems
  tf.py exclude <project> <pattern>...     files nobody may look at; --list shows them, --remove takes one back
  tf.py prep <project>                     JPGs, small video copies, calm spans, voices, contact sheets
  tf.py look <project>                     the shot log: which contact sheet is next, what is wrong or missing in the log
  tf.py places <project>                   stops of the trip, to be named for the maps; --again finds them anew
  tf.py roads <project> [--yes]            real roads for the maps; says what it would send, --yes after the user agreed
  tf.py stats <project>                    numbers of the trip for the closing picture, and how to write it
  tf.py horizon <project> <photo> [<points>]  a panorama with a ruler, or made level along these points of its horizon
  tf.py findmusic <project> "<words>, <words>" [--yes]   free music (CC BY, CC0) in open catalogues; --get 2,5 downloads
  tf.py music <project>                    tracks to choose from, or how the plan music.tsv falls onto the film
  tf.py check <project>                    errors and remarks about the edit list, chapters and their lengths
  tf.py transitions                        names for the transition column of the edit list
  tf.py render <project> [--final]         a 480p draft, or the film in 1080p; --only 5-9 makes only these rows
  tf.py verify <project>                   look for lost pictures, flashes, black, silence in the newest file
  tf.py review <project> [--at 1:23]       the newest film on sheets, one picture per row; or closely around a time
  tf.py set <project> name=value...        title, language, minutes, grade, font, fps
  tf.py tidy <project>                     delete rendered parts; films and the edit list stay
  tf.py status <project>                   where the project stands and what to do next

Media files are only ever read. Every step can be stopped and started again; finished work is kept.
"""
import argparse
import json
import pathlib
import sys

if sys.version_info < (3, 10):  # said here, because an older Python cannot even read the rest
    sys.exit("NO  python: this is %d.%d, needed is 3.10 or newer. Look for python3.12 or similar on this computer, or use docker/tf.sh"
             % sys.version_info[:2])
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tf.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("doctor", help="check what is installed")
    c.add_argument("project", nargs="?")
    c.add_argument("--json", action="store_true")

    c = sub.add_parser("init", help="start a project")
    c.add_argument("media")
    c.add_argument("project")
    c.add_argument("--title", default="")
    c.add_argument("--language", default="en", help="language of captions, e.g. en, uk, es")
    c.add_argument("--minutes", type=float, default=0, help="wanted length; 0 = decide after the scan")

    c = sub.add_parser("scan", help="list the media")
    c.add_argument("project")
    c.add_argument("--json", action="store_true")

    c = sub.add_parser("exclude", help="keep files away from every step")
    c.add_argument("project")
    c.add_argument("patterns", nargs="*", help="file, folder or pattern relative to the media folder")
    c.add_argument("--remove", action="store_true")
    c.add_argument("--list", action="store_true")

    c = sub.add_parser("prep", help="prepare photos, videos and contact sheets")
    c.add_argument("project")
    c.add_argument("--jobs", type=int, default=0, help="files at a time; default: about half of the processor")

    c = sub.add_parser("look", help="the shot log")
    c.add_argument("project")
    c.add_argument("--eyes", default="", metavar="NUMBER", help="the number you see on the test picture")
    c.add_argument("--allow", nargs="+", default=[], metavar="FILE", help="the user wants this private picture in the film")
    for name, about in (("check", "check the edit list"), ("tidy", "delete rendered parts"),
                        ("stats", "numbers for the closing picture"), ("music", "music under the film")):
        sub.add_parser(name, help=about).add_argument("project")
    c = sub.add_parser("places", help="the stops of the trip")
    c.add_argument("project")
    c.add_argument("--again", action="store_true", help="forget places.tsv and find the places anew")
    c = sub.add_parser("roads", help="roads and route for the maps")
    c.add_argument("project")
    c.add_argument("--yes", action="store_true", help="the user agreed to ask the OpenStreetMap server")
    c.add_argument("--file", default="", help="an answer of the server saved before; nothing is sent")
    c = sub.add_parser("findmusic", help="search for free music")
    c.add_argument("project")
    c.add_argument("words", nargs="?", default="", help="in English, e.g. 'bouzouki, calm guitar': every part is searched by itself")
    c.add_argument("--get", default="", metavar="2,5", help="download these numbers of the last search")
    c.add_argument("--yes", action="store_true", help="the user agreed to ask the websites")
    c = sub.add_parser("horizon", help="make the horizon of a panorama level")
    c.add_argument("project")
    c.add_argument("photo", help="as in shots.tsv")
    c.add_argument("points", nargs="?", default="", help="e.g. '0.1,0.52|0.5,0.55|0.9,0.58'")
    sub.add_parser("transitions", help="list the transitions")

    c = sub.add_parser("set", help="change settings")
    c.add_argument("project")
    c.add_argument("pairs", nargs="+", metavar="name=value")

    c = sub.add_parser("render", help="make a draft or the film")
    c.add_argument("project")
    c.add_argument("--final", action="store_true", help="from the originals in 1080p")
    c.add_argument("--only", default="", metavar="A-B", help="only these rows of the edit list")
    c.add_argument("--size", default="", help="e.g. 1920x1080")
    c.add_argument("--music", default="", help="one track for the whole film instead of music.tsv, or none")
    c.add_argument("--music-level", type=float, default=None)
    c.add_argument("--jobs", type=int, default=0)

    c = sub.add_parser("verify", help="check a rendered file")
    c.add_argument("project")
    c.add_argument("file", nargs="?", default="", help="default: the newest one")
    c.add_argument("--json", action="store_true")

    c = sub.add_parser("review", help="the rendered film on sheets")
    c.add_argument("project")
    c.add_argument("file", nargs="?", default="", help="default: the newest one")
    c.add_argument("--at", default="", metavar="1:23", help="only the pictures around this time")
    c = sub.add_parser("status", help="where we are and what is next")
    c.add_argument("project")
    c.add_argument("--json", action="store_true")
    return p


def main() -> int:
    a = parser().parse_args()
    from tflib import doctor
    from tflib.project import Project, TfError
    try:
        if a.cmd == "doctor":
            return doctor.run(a.project, a.json)
        if a.cmd == "init":
            pr = Project.create(a.media, a.project, a.title, a.language, a.minutes)
            print(f"project created: {pr.root}\nnext: scan")
            return 0
        if a.cmd == "transitions":
            from tflib import edl, ff
            print("built in: " + ", ".join(sorted(ff.transitions())) + "\n\nslower, these take an @easing: "
                  + ", ".join(sorted(edl.expressions(edl.GL))) + "\n\neasings: " + ", ".join(sorted(edl.expressions(edl.EASE))))
            return 0
        pr = Project.open(a.project)
        if a.cmd == "exclude":
            from tflib import jobs
            with jobs.alone(pr, "exclude"):
                pr.exclude(a.patterns, a.remove)
            print("\n".join(pr.conf["exclude"]) or "nothing is excluded")
            return 0
        if a.cmd == "status":
            doctor.require()
            from tflib import status
            s = status.of(pr)
            print(json.dumps(s, ensure_ascii=False, indent=1) if a.json else status.text(s))
            return 0
        doctor.require()  # numpy and Pillow are imported below
        if a.cmd == "scan":
            from tflib import scan
            s = scan.run(pr)
            print(json.dumps(s, ensure_ascii=False, indent=1) if a.json else scan.text(s))
            return 0
        if a.cmd == "prep":
            from tflib import jobs, prep
            with jobs.alone(pr, "prep"):
                return prep.run(pr, a.jobs)
        if a.cmd == "set":
            pr.change(a.pairs)
        if a.cmd == "look":
            from tflib import look
            s = look.run(pr)
            if a.allow:
                look.allow(pr, a.allow)
            if first := look.eyes(pr, a.eyes):
                print(first)
                return 1 if a.eyes else 0
            print(look.text(pr, s) + look.best(pr, s) + look.warning(pr, s))
            return 1 if s["wrong"] else 0
        if a.cmd == "places":
            from tflib import geo
            print(geo.text(pr, geo.find(pr, a.again)))
            return 0
        if a.cmd == "stats":
            from tflib import maps
            print(maps.stats_text(pr))
            return 0
        if a.cmd == "findmusic":
            from tflib import findmusic
            print(findmusic.run(pr, a.words, a.get, a.yes))
            return 0
        if a.cmd == "music":
            from tflib import music
            print(music.text(pr))
            return 0
        if a.cmd == "roads":
            from tflib import geo
            print(geo.roads(pr, a.yes, a.file))
            return 0
        if a.cmd == "horizon":
            from tflib import level
            print(level.run(pr, a.photo, a.points))
            return 0
        if a.cmd == "check":
            from tflib import edl
            rows, bad, remarks = edl.load(pr)
            print(edl.report(pr, rows, bad, remarks))
            return 1 if bad else 0
        if a.cmd == "render":
            from tflib import film, jobs
            with jobs.alone(pr, "render --final" if a.final else "render"):
                return film.run(pr, a.final, a.only, a.size, a.music, a.music_level, a.jobs)
        if a.cmd == "review":
            from tflib import review
            print(review.run(pr, a.file, a.at))
            return 0
        if a.cmd == "verify":
            from tflib import verify
            return verify.run(pr, a.file, a.json)
        if a.cmd == "tidy":
            from tflib import film, jobs
            with jobs.alone(pr, "tidy"):
                print(f"{film.tidy(pr):.1f} GB freed")
        return 0
    except TfError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nstopped; run the same command again to go on from here", file=sys.stderr)
        return 130
    return 1


if __name__ == "__main__":
    sys.exit(main())
