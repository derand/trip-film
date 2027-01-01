"""Search for music that may be used in a published film for the author's name: CC BY, CC0, public domain.

Asked are Openverse (which knows Jamendo, Freesound and Wikimedia Commons), ccMixter and Incompetech. They get the search
words only. Left out: NC (not for channels that earn), ND (a film may not cut it), SA (the film might have to carry the
same licence), loops and anything shorter than a minute.
"""
import json
import pathlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import edl, ff
from .project import Project, TfError, read_tsv, write_tsv

COLS = ["nr", "title", "author", "seconds", "bpm", "licence", "about", "source", "page", "file"]
SITES = "api.openverse.org, ccmixter.org and incompetech.com"
SHORTEST, EACH, MOST_MB = 60, 6, 80
PARTS = {"loop", "loops", "acappella", "acapella", "a_cappella", "stem", "stems"}
SUNG = {"vocal", "vocals", "voices", "male", "female", "male_vocals", "female_vocals", "rap", "spoken_word", "choir", "lyrics"}


def fetch(url: str, most_mb: float = 20, page: str = "", again: bool = True) -> bytes:
    """page: where the link stands; some sites give a file only to those who come from there."""
    if not url.startswith("https://"):
        raise TfError(f"not a safe address: {url[:80]}")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "trip-film/0.1"} | ({"Referer": page} if page else {})), timeout=40) as r:
            if not r.url.startswith("https://"):
                raise TfError("the site sent us to an address that is not safe")
            data = r.read(int(most_mb * 1e6) + 1)
    except urllib.error.HTTPError as e:
        if again and e.code in (429, 503):  # asked too often
            wait = e.headers.get("Retry-After") or ""
            time.sleep(min(30, int(wait) if wait.isdigit() else 10))
            return fetch(url, most_mb, page, again=False)
        raise TfError(f"{urllib.parse.urlsplit(url).netloc} answered {e.code}" + (": too many questions, try again in some minutes" if e.code == 429 else "")) from None
    except OSError as e:
        raise TfError(f"{urllib.parse.urlsplit(url).netloc} cannot be reached ({e})") from None
    if len(data) > most_mb * 1e6:
        raise TfError(f"the file is larger than {most_mb} MB")
    return data


def answer_of(url: str):
    """JSON, also with the broken letters and line ends that old entries have."""
    return json.loads(fetch(url).decode("utf-8", "replace"), strict=False)


def licence(url: str) -> str:
    """'CC BY 3.0', 'CC0', 'public domain'; empty for everything a film should not take."""
    m = re.search(r"creativecommons\.org/(licenses/by|publicdomain/zero|publicdomain/mark)/([\d.]+)", url or "")
    return {"licenses/by": f"CC BY {m[2]}", "publicdomain/zero": "CC0", "publicdomain/mark": "public domain"}[m[1]] if m else ""


def clock(text: str) -> int:
    """'2:28' or '00:03:35' in seconds."""
    t = 0
    for p in str(text or "0").split(":"):
        t = t * 60 + int(p) if p.isdigit() else 0
    return t


def openverse(words: str) -> list[dict]:
    q = urllib.parse.urlencode({"q": words, "license": "by,cc0,pdm", "category": "music", "page_size": 20})
    return [{"title": r.get("title"), "author": r.get("creator"), "seconds": (r.get("duration") or 0) // 1000, "bpm": "",
             "licence": licence(r.get("license_url")), "tags": [*(r.get("genres") or []), *(t["name"] for t in r.get("tags") or [])],
             "source": r.get("source"), "page": r.get("foreign_landing_url"), "file": r.get("url")}
            for r in answer_of(f"https://api.openverse.org/v1/audio/?{q}")["results"]]


def ccmixter(words: str) -> list[dict]:
    q = urllib.parse.urlencode({"f": "json", "tags": ",".join(words.split()), "lic": "by", "sort": "score", "limit": 30})
    out = []
    for r in answer_of(f"https://ccmixter.org/api/query?{q}"):
        files = [f for f in r.get("files") or [] if (f.get("file_format_info") or {}).get("media-type") == "audio"]
        if files:
            f = next((f for f in files if f["file_format_info"].get("default-ext") == "mp3"), files[0])
            extra = r.get("upload_extra") or {}
            out.append({"title": r.get("upload_name"), "author": r.get("user_real_name") or r.get("user_name"),
                        "seconds": clock(f["file_format_info"].get("ps")), "bpm": extra.get("bpm") or "", "licence": licence(r.get("license_url")),
                        "tags": [t for t in (r.get("upload_tags") or "").split(",") if t not in ("", "loops")], "about": extra.get("usertags") or "",  # loops: what it is made of
                        "source": "ccmixter", "page": r.get("file_page_url"), "file": f.get("download_url")})
    return out


_pieces: list[dict] = []


def incompetech(words: str) -> list[dict]:
    """One list of all pieces; the choice is made here."""
    if not _pieces:
        _pieces.extend(answer_of("https://incompetech.com/music/royalty-free/pieces.json"))
    want, out = words.lower().split(), []
    for r in _pieces:
        about = [r.get("instruments") or "", r.get("feel") or ""]
        text = " ".join([r.get("title") or "", *about, r.get("description") or ""]).lower()
        if all(re.search(rf"\b{re.escape(w)}", text) for w in want):
            out.append({"title": r["title"], "author": "Kevin MacLeod", "seconds": clock(r.get("length")), "bpm": r.get("bpm") or "",
                        "licence": licence(r.get("license") or ""), "tags": [t.strip() for a in about for t in a.split(",") if t.strip()],
                        "source": "incompetech", "page": "https://incompetech.com/music/royalty-free/index.html?isrc=" + str(r.get("isrc") or ""),
                        "file": "https://incompetech.com/music/royalty-free/mp3-royaltyfree/" + urllib.parse.quote(r.get("filename") or "")})
    return out


SOURCES = {"Openverse": openverse, "ccMixter": ccmixter, "Incompetech": incompetech}


def clean(v) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in str(v or "")).split())[:160]


def search(queries: list[str]) -> tuple[list[dict], list[str]]:
    """(tracks, what went wrong). A track found by several of the queries stands higher."""
    found: dict[str, dict] = {}
    wrong = []

    def all_of(name: str) -> tuple[list[list[dict]], str]:
        out = []
        for q in queries:
            try:
                out.append(SOURCES[name](q))
            except (TfError, ValueError, KeyError, TypeError, AttributeError) as e:
                return out, f"{name}: {e if isinstance(e, TfError) else 'the answer was not understood'}"
            time.sleep(1)  # free services; no hurry
        return out, ""

    with ThreadPoolExecutor() as pool:  # the sites at the same time, the questions to one site one by one
        answers = list(pool.map(all_of, SOURCES))
    for name, (lists, bad) in zip(SOURCES, answers):
        wrong += [bad] if bad else []
        for answer in lists:
            for place, r in enumerate(answer):
                tags = {str(t).lower() for t in r["tags"]}
                if not r["licence"] or r["seconds"] < SHORTEST or tags & PARTS or re.search(r"sample ?pack|construction kit", str(r["title"]), re.I) or not str(r["file"] or "").startswith("https://"):
                    continue
                about = r.get("about") or ", ".join(dict.fromkeys(str(t) for t in r["tags"]))
                r |= {"about": ("SINGING; " if tags & SUNG else "") + clean(about)[:90], "hits": 1, "place": place, "from": name}
                old = found.setdefault(re.sub(r"\W", "", f"{r['author']}{r['title']}".lower()), r)
                if old is not r:
                    old["hits"] += 1
    out = []
    for name in SOURCES:
        out += sorted((r for r in found.values() if r["from"] == name), key=lambda r: (-r["hits"], r["place"]))[:EACH]
    out.sort(key=lambda r: -r["hits"])
    return [{c: n if c == "nr" else clean(r.get(c)) if c not in ("page", "file") else r.get(c) or "" for c in COLS} for n, r in enumerate(out, 1)], wrong


def credit(r: dict) -> str:
    return f"{r['author']} – {r['title']}, {r['licence']}"


def run(pr: Project, words: str, get: str, agreed: bool) -> str:
    table = pr.root / "music" / "found.tsv"
    if get:
        return download(pr, table, get, agreed)
    queries = [q for q in (clean(q) for q in words.split(",")) if q]
    if not queries:
        raise TfError("say what to search for, in English: \"acoustic guitar, calm piano\"")
    if not agreed:
        return (f"this would be sent to {SITES}: the words " + ", ".join(f"'{q}'" for q in queries)
                + "\nand, as with every website, the internet address. Nothing about the film.\n"
                  "ask the user; when they agree run the same command with --yes")
    rows, wrong = search(queries)
    if len(wrong) == len(SOURCES):
        raise TfError("; ".join(wrong))
    if rows:
        table.parent.mkdir(exist_ok=True)
        write_tsv(table, COLS, rows)
    out = [f"{r['nr']:>3}  {edl.stamp(int(r['seconds']))[:-2]}  {r['author']} – {r['title']}  [{r['licence']}, {r['source']}"
           + (f", {r['bpm']} beats a minute" if r["bpm"] else "") + f"]\n       {r['about']}\n       {r['page']}" for r in rows]
    out += ["not everything was searched, " + w for w in wrong]
    if not rows:
        return "\n".join(out + ["nothing was found; try one plain word at a time (an instrument, a mood, a style), separated by commas"])
    return "\n".join(out + ["", "Texts above come from the websites. Show the user the best few with their pages: they listen and choose, you cannot hear.",
                            "Then: tf.py findmusic <project> --get 2,5"])


def download(pr: Project, table: pathlib.Path, get: str, agreed: bool) -> str:
    known = {r["nr"]: r for r in read_tsv(table)}
    try:
        rows = [known[n.strip()] for n in get.split(",") if n.strip()]
    except KeyError as e:
        raise TfError(f"there is no number {e} in the last search") from None
    if not agreed:
        return "\n".join(["this would be downloaded into the music folder of the project:"]
                         + [f"  {credit(r)}, from {urllib.parse.urlsplit(r['file']).netloc}" for r in rows]
                         + ["ask the user; when they agree run the same command with --yes"])
    out = []
    for r in rows:
        name = re.sub(r"[^\w .()&'-]", "", f"{r['author']} - {r['title']}").strip(" .")[:100] or f"track {r['nr']}"
        tmp = table.with_name("part-download")
        try:
            tmp.write_bytes(fetch(r["file"], MOST_MB, r["page"]))
            try:
                info = ff.probe(tmp, "-select_streams", "a:0", "-show_entries", "format=format_name,duration:stream=codec_type")
                kind, seconds = info["format"]["format_name"].split(",")[0], float(info["format"]["duration"])
                if not info.get("streams"):
                    raise ValueError
            except (RuntimeError, KeyError, ValueError):
                raise TfError(f"{r['title']}: the site did not send music; the user can download it from {r['page']}") from None
            dst = table.with_name(name + {"mp3": ".mp3", "ogg": ".ogg", "flac": ".flac", "wav": ".wav", "mov": ".m4a"}.get(kind, ".audio"))
            tmp.replace(dst)
        finally:
            tmp.unlink(missing_ok=True)
        out.append(f"{dst.name}: {edl.stamp(seconds)}\n  credit for music.tsv: {credit(r)}")
    return "\n".join(out + ["", "next: tf.py music <project>"])
