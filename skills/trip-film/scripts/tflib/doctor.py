"""What is installed and what is missing. Only looks, never installs."""
import importlib
import json
import pathlib
import shutil
import sys

from . import ff
from .project import TfError

FILTERS = {"xfade", "zoompan", "xstack", "overlay", "curves", "colorbalance", "vibrance", "unsharp", "vignette", "gblur",
           "loudnorm", "ebur128", "alimiter", "amix", "acrossfade", "movie", "scale", "fade", "tpad", "trim"}
WANTED = {"zscale": "HDR videos from newer phones will look pale without it"}
ENCODERS = {"libx264", "aac", "qtrle", "mjpeg"}
MIN_FFMPEG = (7, 0)  # earlier versions cannot tell how the tiles of an iPhone photo fit together
MIN_PYTHON = (3, 10)
MODULES = {"numpy": "numpy", "PIL": "Pillow"}


def checks(project: str | None = None) -> list[dict]:
    out = []

    def add(name, ok, found, need=""):
        out.append({"name": name, "ok": ok, "found": found, "need": "" if ok else need})

    add("python", sys.version_info[:2] >= MIN_PYTHON, sys.version.split()[0], "Python 3.10 or newer")
    for mod, pkg in MODULES.items():
        try:
            add(pkg, True, importlib.import_module(mod).__version__)
        except ImportError:
            add(pkg, False, "missing", f"the Python package {pkg}, in a virtual environment")
    for name in ("ffmpeg", "ffprobe"):
        line, ver = ff.version(name)
        ok = bool(line) and (ver >= MIN_FFMPEG if ver else name in ("ffmpeg", "ffprobe") and grid_support())
        add(name, ok, f"{line[:70]} ({ff.tool(name)})" if line else "missing", "ffmpeg 7.0 or newer, with ffprobe")
    if out[-2]["found"] != "missing":
        lack = sorted(FILTERS - ff.names("filters")) + sorted(ENCODERS - ff.names("encoders"))
        add("ffmpeg parts", not lack, "all there" if not lack else "missing: " + ", ".join(lack),
            "a full ffmpeg build (with libx264)")
        for f, why in WANTED.items():
            if f not in ff.names("filters"):
                out[-1]["found"] += f"; no {f}: {why}"
    if not project:  # in a container the place without a project is not where the film will be
        return out
    where = pathlib.Path(project).expanduser().resolve()
    while not where.exists():
        where = where.parent
    free = shutil.disk_usage(where).free / 1e9
    add("disk space", free > 10, f"{free:.0f} GB free at {where}", "at least 10 GB; a long film needs more")
    return out


def grid_support() -> bool:
    """For builds without a version number: does ffprobe know stream groups (new in 7.0)?"""
    try:
        return "-show_stream_groups" in ff.run(ff.tool("ffprobe"), "-hide_banner", "-h")
    except (OSError, RuntimeError):
        return False


def run(project: str | None, as_json: bool) -> int:
    res = checks(project)
    good = all(c["ok"] for c in res)
    if as_json:
        print(json.dumps({"ready": good, "checks": res}, ensure_ascii=False, indent=1))
    else:
        for c in res:
            print(f"{'ok ' if c['ok'] else 'NO '} {c['name']}: {c['found']}" + (f"  -> needs {c['need']}" if c["need"] else ""))
        print("ready" if good else "not ready: offer the user the ways to install what is missing, install nothing unasked")
    return 0 if good else 1


def require() -> None:
    bad = [f"{c['name']} ({c['need']})" for c in checks() if not c["ok"] and c["name"] != "disk space"]
    if bad:
        raise TfError("missing: " + "; ".join(bad) + ". See: doctor")
