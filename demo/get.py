#!/usr/bin/env python3
"""Download the demo material: python3 demo/get.py <new folder> [<list>, default estonia.tsv]

The files come from Wikimedia Commons, one after another, and are checked against the list. Photos stay as they are. Videos on
Commons have lost their date and position, so these are written into the copies from the list (the pictures are not touched).
Needs Python 3.10 and ffmpeg. Stopped? Start it again, finished files are kept.
"""
import csv
import hashlib
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

AGENT = "trip-film-demo/1.0"
PAUSE_S = 2  # a guest does not hurry


def fetch(url: str, dst: pathlib.Path, sha1: str) -> None:
    for wait in (30, 120, 300, 0):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=60) as r, dst.open("wb") as f:
                h = hashlib.sha1()
                while block := r.read(1 << 20):
                    h.update(block)
                    f.write(block)
            if h.hexdigest() == sha1:
                return
            problem = "not the file of the list"
        except (urllib.error.URLError, OSError) as e:
            problem = str(e)
        print(f"  {problem}" + (f", again in {wait} s" if wait else ""), flush=True)
        time.sleep(wait)
    sys.exit(f"could not get {url}")


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):
        sys.exit(__doc__)
    out = pathlib.Path(sys.argv[1]).expanduser()
    table = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else pathlib.Path(__file__).with_name("estonia.tsv")
    with table.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    todo = [r for r in rows if not (out / r["file"]).is_file()]
    print(f"{len(todo)} of {len(rows)} files to get, {sum(int(r['bytes']) for r in todo) / 1e9:.1f} GB", flush=True)
    out.mkdir(parents=True, exist_ok=True)
    for n, r in enumerate(todo, 1):
        print(f"{n}/{len(todo)} {r['file']}, {int(r['bytes']) / 1e6:.0f} MB", flush=True)
        raw, part = out / ".download", out / (".part" + pathlib.Path(r["file"]).suffix)
        fetch(r["url"], raw, r["sha1"])
        if r["lat"]:
            tags = [f"creation_time={r['date']}Z", f"location={float(r['lat']):+09.5f}{float(r['lon']):+010.5f}/"]
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy",
                            *(x for t in tags for x in ("-metadata", t)), str(part)], check=True)
            part.replace(out / r["file"])
            raw.unlink()
        else:
            raw.replace(out / r["file"])
        time.sleep(PAUSE_S)
    print(f"ready: {out}")


if __name__ == "__main__":
    main()
