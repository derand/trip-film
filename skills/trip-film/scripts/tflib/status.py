"""Where the project stands, read from the files the steps leave behind."""
from . import jobs
from .project import Project, TfError, read_tsv


def of(pr: Project) -> dict:
    rows = read_tsv(pr.table)
    ok = {r["file"] for r in rows if r["state"] == "ok"}
    failed = {r["file"] for r in read_tsv(pr.root / "failed.tsv")}
    index = read_tsv(pr.sheets / "index.tsv")
    s = {k: pr.conf[k] for k in ("title", "media", "language", "minutes", "fps", "grade")}
    s |= {"excluded": pr.conf["exclude"], "files": len(ok), "failed": sorted(failed)}
    done = {"scan": bool(rows), "prep": bool(ok) and ok - failed == {r["file"] for r in index}, "look": False, "edl": False,
            "draft": False, "final": False}
    s["steps"], s["running"] = done, jobs.running(pr)
    if s["running"]:
        s["next"] = f"wait, this is still at work: {s['running']}"
        return s
    if not done["scan"]:
        s["next"] = "scan"
        return s
    if not done["prep"]:
        s["next"] = "prep (before it, ask the user which files must not be shown to the AI provider: exclude)"
        return s
    from . import look
    log = look.run(pr)
    done["look"] = not log["todo"] and not log["wrong"]
    if not done["look"]:
        s["next"] = f"look ({len(log['todo'])} of {log['sheets']} contact sheets to go, {len(log['wrong'])} with mistakes)"
        return s
    edl_file = pr.root / "edl.tsv"
    if not edl_file.is_file():
        s["next"] = "agree the story with the user, then write the edit list edl.tsv from shots.tsv (references/editing.md)"
        s["open"] = extras(pr, rows)
        return s
    from . import edl
    try:
        errors = edl.load(pr)[1]
    except TfError as e:
        errors = [str(e)]
    done["edl"] = not errors
    if errors:
        s["next"] = f"check ({len(errors)} mistakes in the edit list)"
        return s
    s["open"] = extras(pr, rows)
    newer = lambda p: p.stat().st_mtime > edl_file.stat().st_mtime
    drafts = sorted((pr.root / "drafts").glob("draft-*.mp4"), key=lambda p: p.stat().st_mtime)
    s["last_draft"] = str(drafts[-1]) if drafts else ""
    done["draft"] = bool(drafts) and newer(drafts[-1])
    film = pr.root / "final/film.mp4"
    done["final"] = film.is_file() and newer(film)
    s["next"] = ("nothing, the film is ready: " + str(film)) if done["final"] else \
        "show the draft to the user and collect corrections; when they are happy: render --final" if done["draft"] else "render"
    return s


def extras(pr: Project, rows: list[dict]) -> list[str]:
    """Good things that are not there yet; the film can be made without them."""
    out, there = [], lambda name: (pr.root / name).is_file()
    if any(r.get("lat") for r in rows):
        if not there("places.tsv"):
            out.append("maps: places")
        elif not any((pr.root / "map").glob("roads_*")):
            out.append("real roads on the maps: roads")
        if not there("stats.tsv"):
            out.append("closing picture with the numbers of the trip: stats")
    if not there("music.tsv"):
        out.append("music: the user's own, or findmusic")
    return out


def text(s: dict) -> str:
    out = [f"{s['title']}: {s['files']} files from {s['media']}"]
    out += [f"[{'x' if done else ' '}] {name}" for name, done in s["steps"].items()]
    if s["excluded"]:
        out.append("excluded: " + ", ".join(s["excluded"]))
    if s["failed"]:
        out.append("failed: " + ", ".join(s["failed"]))
    if s.get("open") and not s["steps"]["final"]:
        out.append("not there yet: " + "; ".join(s["open"]))
    return "\n".join(out + ["next: " + s["next"]])
