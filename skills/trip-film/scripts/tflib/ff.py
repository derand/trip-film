"""Finding and running ffmpeg. TF_FFMPEG / TF_FFPROBE point to other binaries than the ones in PATH."""
import json
import os
import pathlib
import re
import shutil
import subprocess


def tool(name: str) -> str:
    return os.environ.get("TF_" + name.upper()) or shutil.which(name) or name


class Killed(RuntimeError):
    """The system stopped the program, nearly always because memory ran out."""


def run(*cmd: str) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL)
    if r.returncode in (-9, 137):
        raise Killed("stopped by the system, probably out of memory")
    if r.returncode:
        raise RuntimeError((r.stderr or "").strip()[-300:] or f"exit code {r.returncode}")
    return r.stdout


def ffmpeg(*args: str) -> str:
    return run(tool("ffmpeg"), "-v", "error", "-y", *args)


def probe(path: pathlib.Path, *args: str) -> dict:
    return json.loads(run(tool("ffprobe"), "-v", "error", *args, "-of", "json", str(path)) or "{}")


def version(name: str) -> tuple[str, tuple[int, int] | None]:
    """(first line, (major, minor)); a git build ('N-12345-g...') has no number and gives None."""
    try:
        line = run(tool(name), "-version").split("\n", 1)[0]
    except (OSError, RuntimeError):
        return "", None
    m = re.search(r"version n?(\d+)\.(\d+)", line)
    return line, (int(m[1]), int(m[2])) if m else None


def names(kind: str) -> set[str]:
    """Names of the filters or encoders this ffmpeg has."""
    out = run(tool("ffmpeg"), "-hide_banner", "-" + kind)
    return {p[1] for p in (ln.split() for ln in out.splitlines()) if len(p) > 2}
