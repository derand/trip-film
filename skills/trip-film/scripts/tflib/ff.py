"""Finding and running ffmpeg. TF_FFMPEG / TF_FFPROBE point to other binaries than the ones in PATH."""
import functools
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


def run(*cmd: str, cwd=None) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL, cwd=cwd)
    if r.returncode in (-9, 137):
        raise Killed("stopped by the system, probably out of memory")
    if r.returncode:
        raise RuntimeError((r.stderr or "").strip()[-600:] or f"exit code {r.returncode}")
    return r.stdout


def ffmpeg(*args: str, cwd=None) -> str:
    return run(tool("ffmpeg"), "-v", "error", "-y", *args, cwd=cwd)


def probe(path: pathlib.Path, *args: str) -> dict:
    return json.loads(run(tool("ffprobe"), "-v", "error", *args, "-of", "json", str(path)) or "{}")


def frames(path: pathlib.Path) -> int:
    """Video frames in a file, counted without decoding."""
    s = probe(path, "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets")["streams"]
    return int(s[0]["nb_read_packets"])


def video_info(path: pathlib.Path) -> dict:
    """Size as shown on screen, frame rate, length, tags, HDR, sound."""
    info = probe(path, "-show_entries", "format=duration:format_tags:stream=codec_type,width,height,avg_frame_rate,"
                 "color_transfer:stream_disposition=attached_pic:stream_side_data=rotation")
    vs = [s for s in info.get("streams", []) if s.get("codec_type") == "video" and s.get("width")
          and not (s.get("disposition") or {}).get("attached_pic")]
    if not vs:
        raise RuntimeError("no picture in the file")
    v = vs[0]
    turn = next((abs(int(d["rotation"])) for d in v.get("side_data_list", []) if "rotation" in d), 0)
    w, h = (v["height"], v["width"]) if turn % 180 == 90 else (v["width"], v["height"])
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    fmt = info.get("format", {})
    return {"width": w, "height": h, "seconds": float(fmt.get("duration") or 0), "tags": fmt.get("tags") or {},
            "fps": round(float(num) / float(den or 1), 3) if float(den or 1) else 0.0,
            "hdr": v.get("color_transfer") in ("arib-std-b67", "smpte2084"),
            "sound": any(s.get("codec_type") == "audio" for s in info["streams"])}


def to_sdr(info: dict) -> str:
    """Newer phones film in HDR; shown as it is on an ordinary screen that looks grey and flat."""
    if not info["hdr"] or "zscale" not in names("filters"):
        return ""
    return ("zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")


def version(name: str) -> tuple[str, tuple[int, int] | None]:
    """(first line, (major, minor)); a git build ('N-12345-g...') has no number and gives None."""
    try:
        line = run(tool(name), "-version").split("\n", 1)[0]
    except (OSError, RuntimeError):
        return "", None
    m = re.search(r"version n?(\d+)\.(\d+)", line)
    return line, (int(m[1]), int(m[2])) if m else None


@functools.cache
def names(kind: str) -> frozenset[str]:
    """Names of the filters or encoders this ffmpeg has."""
    out = run(tool("ffmpeg"), "-hide_banner", "-" + kind)
    return frozenset(p[1] for p in (ln.split() for ln in out.splitlines()) if len(p) > 2)


@functools.cache
def transitions() -> frozenset[str]:
    """The transitions of this ffmpeg's xfade filter."""
    out = run(tool("ffmpeg"), "-hide_banner", "-h", "filter=xfade")
    return frozenset(m[1] for m in re.finditer(r"^ {5}(\w+) +-?\d+ +\.\.FV", out, re.M)) - {"custom"}
