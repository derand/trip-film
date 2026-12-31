#!/usr/bin/env python3
"""trip-film: one command for every step of making a film from a folder of photos and videos.

  tf.py doctor [<project>]                 check ffmpeg, Python packages and disk space (installs nothing)
  tf.py init <media folder> <project>      start a project next to the media, never inside it
  tf.py scan <project>                     what is in the folder: days, counts, places on the map, problems
  tf.py exclude <project> <pattern>...     files nobody may look at; --list shows them, --remove takes one back
  tf.py prep <project>                     JPGs, small video copies, calm spans, contact sheets
  tf.py status <project>                   where the project stands and what to do next

Media files are only ever read. Every step can be stopped and started again; finished work is kept.
"""
import argparse
import json
import pathlib
import sys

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
        pr = Project.open(a.project)
        if a.cmd == "exclude":
            pr.exclude(a.patterns, a.remove)
            print("\n".join(pr.conf["exclude"]) or "nothing is excluded")
            return 0
        if a.cmd == "status":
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
            from tflib import prep
            return prep.run(pr, a.jobs)
    except TfError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nstopped; run the same command again to go on from here", file=sys.stderr)
        return 130
    return 1


if __name__ == "__main__":
    sys.exit(main())
