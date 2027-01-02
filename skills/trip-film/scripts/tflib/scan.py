"""List the media: capture time on one local-time scale, GPS, length, size. Nothing leaves the computer.

Capture time:
  photos            EXIF DateTimeOriginal (the camera's local time)
  iPhone videos     com.apple.quicktime.creationdate (local time with its UTC offset)
  DJI, GoPro        creation_time holds local time although it is marked as UTC
  other videos      creation_time in UTC, moved by the UTC offset of the nearest iPhone file, else of this computer
  no date inside    a date in the file name, else none (file times change when files are copied)
"""
import os
import pathlib
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import PIL.Image

from . import ff
from .project import Project, TfError, nfc, write_tsv

VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".mts", ".avi"}
PHOTO = {".heic", ".heif", ".jpg", ".jpeg", ".png"}
COLS = ["file", "kind", "date", "date_from", "lat", "lon", "seconds", "width", "height", "fps", "hdr", "orient", "state"]
NAMED = 12  # so many files are listed by name
LIVE_MAX = 4.0  # a short clip with the name of a photo is the moving half of a live photo
PIL.Image.MAX_IMAGE_PIXELS = 400_000_000  # panoramas are large, not hostile

LOCAL_CAMERAS = re.compile(r"^(DJI_|GX\d|GH\d|GOPR|GP\d)", re.I)
ISO6709 = re.compile(r"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)")
NAME_DATE = re.compile(r"(?<!\d)(20\d\d)[-_.]?([01]\d)[-_.]?([0-3]\d)(?:[-_ T.]*([0-2]\d)[-_.:]?([0-5]\d)[-_.:]?([0-5]\d)|(?!\d))")


def exif_of(path: pathlib.Path) -> PIL.Image.Exif:
    """EXIF of a photo; Pillow cannot open HEIC, so there the TIFF header is looked up inside the file."""
    if path.suffix.lower() not in (".heic", ".heif"):
        with PIL.Image.open(path) as im:
            return im.getexif()
    data = path.read_bytes()
    e = PIL.Image.Exif()
    for mark in (b"Exif\x00\x00MM\x00\x2a", b"Exif\x00\x00II\x2a\x00", b"MM\x00\x2a", b"II\x2a\x00"):
        k = data.find(mark)
        if k >= 0:
            e.load(data[k:k + 1_000_000])
            break
    return e


def degrees(v, ref) -> float | None:
    try:
        d = float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        return None
    return -d if ref in ("S", "W") else d


def position(lat, lon) -> dict:
    """0,0 is what cameras write when they do not know."""
    if lat is None or lon is None or lat != lat or lon != lon or (abs(lat) < 0.01 and abs(lon) < 0.01):
        return {}
    return {"lat": f"{lat:.6f}", "lon": f"{lon:.6f}"} if abs(lat) <= 90 and abs(lon) <= 180 else {}


def name_date(path: pathlib.Path) -> tuple[str, str]:
    m = NAME_DATE.search(path.stem)
    if m:
        try:
            d = datetime(*(int(x or 0) for x in m.groups()))
            return d.isoformat(), "file name" if m[4] else "file name (day only)"
        except ValueError:
            pass
    return "", "none"


def photo(path: pathlib.Path) -> dict:
    e = exif_of(path)
    r = {"kind": "photo", "orient": int(e.get(0x0112) or 1), "seconds": 0}
    raw = str(e.get_ifd(0x8769).get(36867) or e.get(306) or "")
    try:
        r["date"], r["date_from"] = datetime.strptime(raw[:19], "%Y:%m:%d %H:%M:%S").isoformat(), "exif"
    except ValueError:
        r["date"], r["date_from"] = name_date(path)
    g = e.get_ifd(0x8825)
    if 2 in g and 4 in g:
        r |= position(degrees(g[2], g.get(1)), degrees(g[4], g.get(3)))
    if path.suffix.lower() not in (".heic", ".heif"):
        with PIL.Image.open(path) as im:
            r["width"], r["height"] = im.size
    r["camera"] = bool(e.get(271) or e.get(272))
    return r


def video(path: pathlib.Path) -> dict:
    info = ff.video_info(path)
    tags = {k.lower(): v for k, v in info["tags"].items()}  # Matroska and WebM write the names in capitals
    r = {"kind": "video", "orient": 1, "seconds": round(info["seconds"], 2), "width": info["width"], "height": info["height"],
         "fps": info["fps"], "hdr": "yes" if info["hdr"] else ""}
    apple, made = tags.get("com.apple.quicktime.creationdate"), tags.get("creation_time")
    if apple:
        r["date"], r["date_from"] = apple[:19], "iphone"
        m = re.search(r"([+-])(\d\d):?(\d\d)$", apple)
        if m:
            r["offset"] = (1 if m[1] == "+" else -1) * (int(m[2]) * 60 + int(m[3]))
    elif made and made[:4] > "1980":
        r["date"], r["date_from"] = made[:19], "camera local" if LOCAL_CAMERAS.match(path.name) else "utc"
    else:
        r["date"], r["date_from"] = name_date(path)
    for k in ("com.apple.quicktime.location.iso6709", "location", "location-eng"):
        m = ISO6709.match(tags.get(k) or "")
        if m:
            r |= position(float(m[1]), float(m[2]))
            break
    return r


def utc_to_local(rows: list[dict]) -> None:
    known = [(datetime.fromisoformat(r["date"]) - timedelta(minutes=r["offset"]), r["offset"]) for r in rows if "offset" in r]
    for r in rows:
        if r.get("date_from") != "utc":
            continue
        t = datetime.fromisoformat(r["date"])
        near = min(known, key=lambda k: abs(k[0] - t), default=None)
        if near and abs(near[0] - t) < timedelta(days=3):
            off, how = timedelta(minutes=near[1]), "utc + offset of an iphone file"
        else:
            off, how = t.replace(tzinfo=timezone.utc).astimezone().utcoffset(), "utc + offset of this computer"
        r["date"], r["date_from"] = (t + off).isoformat(), how


def run(pr: Project) -> dict:
    files, other = [], Counter()
    for p in sorted(pr.media.rglob("*")):
        rel = p.relative_to(pr.media)
        if any(x.startswith(".") for x in rel.parts) or not p.is_file():
            continue
        if p.suffix.lower() in VIDEO | PHOTO:
            files.append((nfc(rel.as_posix()), p))
        else:
            other[p.suffix.lower() or "no extension"] += 1
    if not files:
        raise TfError(f"no photos or videos in {pr.media}")

    def look(item) -> dict:
        rel, p = item
        if pr.excluded(rel):  # not even opened
            return {"file": rel, "kind": "video" if p.suffix.lower() in VIDEO else "photo", "state": "excluded"}
        try:
            return {"file": rel, "state": "ok"} | (video(p) if p.suffix.lower() in VIDEO else photo(p))
        except Exception as e:  # one broken file must not stop the rest
            return {"file": rel, "kind": "video" if p.suffix.lower() in VIDEO else "photo",
                    "state": "broken: " + (str(e).strip().split("\n")[-1][:120] or type(e).__name__)}

    with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as ex:
        rows = list(ex.map(look, files))
    utc_to_local(rows)
    stems = {r["file"].rsplit(".", 1)[0].lower() for r in rows if r["kind"] == "photo"}
    for r in rows:
        if r["kind"] == "video" and r["state"] == "ok" and float(r["seconds"]) <= LIVE_MAX \
                and r["file"].rsplit(".", 1)[0].lower() in stems:
            r["state"] = "live photo part"
    rows.sort(key=lambda r: (r.get("date") or "9999", r["file"]))
    if not pr.conf["fps"]:
        pr.conf["fps"] = film_fps(rows)
        pr.save()
    write_tsv(pr.table, COLS, rows)
    return summary(rows, other)


def film_fps(rows: list[dict]) -> int:
    """The film runs at the rate most of the footage was taken at, so that movement stays even."""
    votes: Counter = Counter()
    for r in rows:
        if r["kind"] == "video" and r["state"] == "ok":
            f = r["fps"]
            votes[24 if 23 < f < 24.5 or 47 < f < 48.5 else 25 if 24.5 <= f < 26 or 49 < f < 51 else 30] += float(r["seconds"])
    return votes.most_common(1)[0][0] if votes else 30


def summary(rows: list[dict], other: Counter) -> dict:
    ok = [r for r in rows if r["state"] == "ok"]
    days = Counter((r.get("date") or "no date")[:10] for r in ok)
    gps = [r for r in ok if r.get("lat")]
    s = {"photos": sum(r["kind"] == "photo" for r in ok), "videos": sum(r["kind"] == "video" for r in ok),
         "video_minutes": round(sum(float(r["seconds"]) for r in ok) / 60, 1),
         "days": dict(sorted(days.items())), "with_gps": len(gps),
         "excluded": sum(r["state"] == "excluded" for r in rows),
         "live_photo_parts": sum(r["state"] == "live photo part" for r in rows),
         "broken": {r["file"]: r["state"][8:] for r in rows if r["state"].startswith("broken")},
         "no_camera": [r["file"] for r in ok if r.get("camera") is False],
         "time_guessed": sum("computer" in (r.get("date_from") or "") for r in ok),
         "other_files": dict(other)}
    if gps:
        la, lo = [float(r["lat"]) for r in gps], [float(r["lon"]) for r in gps]
        s["area"] = {"south": min(la), "north": max(la), "west": min(lo), "east": max(lo)}
    return s


def text(s: dict) -> str:
    out = [f"{s['photos']} photos, {s['videos']} videos ({s['video_minutes']} min), {s['with_gps']} with a position",
           "days: " + ", ".join(f"{d} ({n})" for d, n in s["days"].items())]
    if "area" in s:
        a = s["area"]
        out.append(f"area: {a['south']:.2f}..{a['north']:.2f} N, {a['west']:.2f}..{a['east']:.2f} E")
    for k, label in (("excluded", "excluded"), ("live_photo_parts", "live photo clips skipped"),
                     ("time_guessed", "videos whose hour is a guess (this computer's time zone)")):
        if s[k]:
            out.append(f"{label}: {s[k]}")
    if some := s["no_camera"]:
        out.append(f"photos that name no camera, perhaps screenshots, scans or from a messenger: {len(some)}: " + ", ".join(some[:NAMED])
                   + (" …" if len(some) > NAMED else "") + "\n  ask the user before prep whether documents, passwords or messages are among them")
    out += [f"cannot be read: {f} ({why})" for f, why in s["broken"].items()]
    if s["other_files"]:
        out.append("not used: " + ", ".join(f"{n} {e}" for e, n in s["other_files"].items()))
    return "\n".join(out)
