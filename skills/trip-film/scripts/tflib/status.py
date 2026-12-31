"""Where the project stands, read from the files the steps leave behind."""
from .project import Project, read_tsv


def of(pr: Project) -> dict:
    rows = read_tsv(pr.table)
    ok = [r for r in rows if r["state"] == "ok"]
    failed = {r["file"] for r in read_tsv(pr.root / "failed.tsv")}
    index = read_tsv(pr.sheets / "index.tsv")
    shown = {r["file"] for r in index}
    s = {"title": pr.conf["title"], "media": str(pr.media), "language": pr.conf["language"], "minutes": pr.conf["minutes"],
         "excluded": pr.conf["exclude"], "files": len(ok), "failed": sorted(failed),
         "steps": {"scan": bool(rows), "prep": bool(ok) and {r["file"] for r in ok} - failed == shown},
         "sheets": sorted({r["sheet"] for r in index})}
    if not s["steps"]["scan"]:
        s["next"] = "scan"
    elif not s["steps"]["prep"]:
        s["next"] = "prep (before it, ask the user which files must not be shown to the AI provider: exclude)"
    else:
        s["next"] = f"look at the {len(s['sheets'])} contact sheets in {pr.sheets}"
    return s


def text(s: dict) -> str:
    out = [f"{s['title']}: {s['files']} files from {s['media']}"]
    out += [f"[{'x' if done else ' '}] {name}" for name, done in s["steps"].items()]
    if s["excluded"]:
        out.append("excluded: " + ", ".join(s["excluded"]))
    if s["failed"]:
        out.append("failed: " + ", ".join(s["failed"]))
    return "\n".join(out + ["next: " + s["next"]])
