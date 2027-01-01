"""The project folder: settings, state and the paths of everything the steps write."""
import fnmatch
import json
import os
import pathlib
import shutil
import tempfile
import unicodedata

VERSION = 1


class TfError(Exception):
    """A problem the user or the agent can fix; printed without a traceback."""


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)  # macOS may hand out decomposed names


def write_text(path: pathlib.Path, text: str) -> None:
    """Whole file or nothing: a stopped run never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".part-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


def write_tsv(path: pathlib.Path, cols: list[str], rows: list[dict]) -> None:
    clean = lambda v: "" if v is None else " ".join(str(v).split())
    write_text(path, "\n".join(["\t".join(cols)] + ["\t".join(clean(r.get(c)) for c in cols) for r in rows]) + "\n")


def read_tsv(path: pathlib.Path) -> list[dict]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").split("\n")
    cols = lines[0].split("\t")
    return [dict(zip(cols, ln.split("\t"))) for ln in lines[1:] if ln]


class Project:
    def __init__(self, root: pathlib.Path, conf: dict):
        self.root, self.conf = root, conf
        self.media = pathlib.Path(conf["media"])
        self.table = root / "media.tsv"      # one row per media file
        self.photos = root / "photos"        # upright JPGs: photos/<path in the media folder>.jpg
        self.proxy = root / "proxy"          # small video copies: proxy/<path in the media folder>.mp4
        self.calm = root / "calm.tsv"        # calm camera spans of every video
        self.sound = root / "sound.tsv"      # where a voice, wind or something loud is heard
        self.sheets = root / "sheets"        # contact sheets + index.tsv

    @classmethod
    def create(cls, media: str, project: str, title: str, language: str, minutes: float) -> "Project":
        m, p = pathlib.Path(media).expanduser().resolve(), pathlib.Path(project).expanduser().resolve()
        if not m.is_dir():
            raise TfError(f"no such folder: {m}")
        if p == m or m in p.parents:
            raise TfError("the project must be outside the media folder: the originals stay untouched")
        if p in m.parents:
            raise TfError("the media folder must not be inside the project")
        if (p / "project.json").exists():
            raise TfError(f"there is a project already: {p}")
        if p.is_dir() and any(x.name != ".DS_Store" for x in p.iterdir()):
            raise TfError(f"the folder is not empty: {p}")
        pr = cls(p, {"version": VERSION, "media": str(m), "title": title or m.name, "language": language,
                     "minutes": minutes, "fps": 0, "grade": "balanced", "font": "", "exclude": []})
        pr.save()
        return pr

    @classmethod
    def open(cls, project: str) -> "Project":
        p = pathlib.Path(project).expanduser().resolve()
        try:
            conf = json.loads((p / "project.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise TfError(f"no project here: {p} (start one with: init)") from None
        except ValueError as e:
            raise TfError(f"project.json is damaged: {e}") from None
        if conf.get("version") != VERSION:
            raise TfError(f"project version {conf.get('version')} is not supported, this is version {VERSION}")
        pr = cls(p, conf)
        if not pr.media.is_dir():
            raise TfError(f"the media folder is gone: {pr.media} (is the disk connected?)")
        return pr

    def save(self) -> None:
        write_text(self.root / "project.json", json.dumps(self.conf, ensure_ascii=False, indent=1) + "\n")

    def file(self, rel: str) -> pathlib.Path:
        """The original. media.tsv holds composed names; on disk a name may be decomposed."""
        p = self.media / rel
        if p.exists():
            return p
        return next((q for q in self.media.rglob("*") if nfc(q.relative_to(self.media).as_posix()) == rel), p)

    def jpg(self, rel: str) -> pathlib.Path:
        return self.photos / (rel + ".jpg")

    def mp4(self, rel: str) -> pathlib.Path:
        return self.proxy / (rel + ".mp4")

    def change(self, pairs: list[str]) -> None:
        from .film import GRADES
        for x in pairs:
            k, eq, v = x.partition("=")
            try:
                if not eq or k not in ("title", "language", "minutes", "grade", "font", "fps"):
                    raise TfError("settings: title, language, minutes, grade, font, fps; write them as name=value")
                if k == "grade" and v not in GRADES:
                    raise TfError("grade is one of " + ", ".join(GRADES))
                if k == "fps" and v not in ("24", "25", "30"):
                    raise TfError("fps is 24, 25 or 30")
                if k == "font" and v:
                    v = str(pathlib.Path(v).expanduser().resolve())
                    if not pathlib.Path(v).is_file():
                        raise TfError(f"no such font file: {v}")
                self.conf[k] = float(v) if k == "minutes" else int(v) if k == "fps" else v
            except ValueError:
                raise TfError(f"'{v}' is not a number") from None
        self.save()

    # -- files nobody may look at -------------------------------------------------------------------------------
    def excluded(self, rel: str) -> bool:
        rel = nfc(rel)
        for pat in self.conf["exclude"]:
            pat = pat.rstrip("/")
            if rel == pat or rel.startswith(pat + "/") or fnmatch.fnmatchcase(rel, pat) \
                    or ("/" not in pat and fnmatch.fnmatchcase(rel.rsplit("/", 1)[-1], pat)):
                return True
        return False

    def exclude(self, patterns: list[str], remove: bool = False) -> None:
        cur = self.conf["exclude"]
        for x in patterns:
            x = nfc(x)
            try:  # a full path is accepted too
                x = pathlib.Path(x).relative_to(self.media).as_posix() if x.startswith("/") else x.removeprefix("./")
            except ValueError:
                raise TfError(f"not inside the media folder: {x}") from None
            if remove:
                if x not in cur:
                    raise TfError(f"not in the list: {x}")
                cur.remove(x)
            else:
                files = [nfc(p.relative_to(self.media).as_posix()) for p in self.media.rglob("*") if p.is_file()]
                before, self.conf["exclude"] = cur, [x]
                hit = any(self.excluded(f) for f in files)
                self.conf["exclude"] = before
                if not hit:  # a typo here would show a private file to the AI provider
                    raise TfError(f"no file matches '{x}'; nothing was excluded by it")
                if x not in cur:
                    cur.append(x)
        self.save()
        if patterns:
            self.forget_excluded()

    def forget_excluded(self) -> None:
        """Remove what was already made from excluded files; contact sheets may show them, so all of them go."""
        for base in (self.photos, self.proxy):
            for f in list(base.rglob("*")) if base.is_dir() else []:
                if f.is_file() and self.excluded(f.relative_to(base).with_suffix("").as_posix()):
                    f.unlink()
        if any(self.excluded(r["file"]) for r in read_tsv(self.sheets / "index.tsv")):
            shutil.rmtree(self.sheets)
            shutil.rmtree(self.root / "cache", ignore_errors=True)  # rendered parts have no names to pick by
            for f in ("shots.tsv", "calm.tsv", "motion.tsv", ".calm-done", "sound.tsv", ".sound-done"):
                (self.root / f).unlink(missing_ok=True)
            print("the contact sheets are made again without these files; drafts rendered before may still show them")
        (self.root / "map/route.json").unlink(missing_ok=True)
        if (self.root / "places.tsv").is_file():
            print("places.tsv may still have a place that came from these files: hide or delete such rows")
        self.table.unlink(missing_ok=True)  # the next scan writes it again
