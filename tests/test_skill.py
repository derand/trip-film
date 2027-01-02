"""The instructions say what the code does: commands, columns and effects that do not exist would mislead an agent."""
import pathlib
import re
import tempfile
import unittest

from test_film import HEAD, ROWS, sees, write_log
from test_prep import clip, jpg, tf
from tflib import edl, film, jobs, music, review
from tflib.project import TfError

SKILL = pathlib.Path(__file__).resolve().parents[1] / "skills/trip-film"
DOCS = {p.name: p.read_text(encoding="utf-8") for p in [SKILL / "SKILL.md", *(SKILL / "references").glob("*.md")]}


class Words(unittest.TestCase):
    def test_front(self):
        head = DOCS["SKILL.md"].split("---\n")[1]
        field = dict(ln.split(": ", 1) for ln in head.splitlines())
        self.assertEqual(field["name"], SKILL.name)
        self.assertLessEqual(len(field["description"]), 1024)
        self.assertLessEqual(len(field["compatibility"]), 500)
        self.assertLess(len(DOCS["SKILL.md"].split()), 2000)

    def test_links(self):
        for name, text in DOCS.items():
            for link in re.findall(r"\]\(([^)#]+)\)", text):
                if "://" not in link:
                    base = SKILL if name == "SKILL.md" else SKILL / "references"
                    self.assertTrue((base / link).is_file(), f"{name}: {link}")

    def test_commands(self):
        known = set(re.findall(r"^  tf\.py (\w+)", tf("--help"), re.M))
        shell = (SKILL / "docker/tf.sh").read_text(encoding="utf-8")
        for name, text in DOCS.items():
            used = set(re.findall(r"`tf (\w+)", text))
            self.assertLessEqual(used, known, name)
        for c in known - {"doctor", "init", "transitions"}:
            self.assertRegex(shell, rf"[| ]{c}[|)]", c)
        self.assertLessEqual({"status", "scan", "prep", "look", "check", "render", "review", "verify", "music"},
                             set(re.findall(r"`tf (\w+)", DOCS["SKILL.md"])) | {"check"})

    def test_edit_list(self):
        text = DOCS["editing.md"]
        for c in edl.COLS:
            self.assertIn(f"`{c}`", text)
        for name in edl.effects(""):
            if name not in ("turn", "speed"):
                self.assertIn(f"`{name}=", text)
        for fx in re.findall(r"`((?:zoom|horizon|map|collage|split|at)=[^`]+|rot[lr]|x[\d.]+)`", text):
            edl.effects(fx)
        for g in film.GRADES:
            self.assertIn(g, text)
        self.assertIn(HEAD, text)
        for block in re.findall(r"```\n(.*?)```", text, re.S):
            self.assertEqual({len(ln.split("\t")) for ln in block.splitlines()}, {len(edl.COLS)})
        self.assertIn("\t".join(music.COLS), DOCS["music.md"])
        for block in re.findall(r"```\n(.*?)```", DOCS["music.md"], re.S):
            self.assertEqual({len(ln.split("\t")) for ln in block.splitlines()}, {len(music.COLS)})


class Review(unittest.TestCase):
    def test_sheets(self):
        with tempfile.TemporaryDirectory() as td:
            base = pathlib.Path(td).resolve()
            m, root = base / "media", base / "film"
            clip(m / "phone/a b's.mp4", 6, ["creation_time=2021-06-01T08:00:00Z"], "testsrc2=s=640x360:r=30")
            clip(m / "phone/tall.mp4", 8, ["creation_time=2021-06-02T09:00:00Z"], "testsrc2=s=360x640:r=30")
            for k, n in enumerate(("one", "two", "tall")):
                jpg(m / f"phone/{n}.jpg", (900, 1200), f"2021:06:01 10:0{k}:00", color=(200, 60 * k, 60))
            jpg(m / "phone/pano.jpg", (4000, 900), "2021:06:02 08:00:00", color=(90, 160, 160))
            tf("init", m, root)
            tf("prep", root)
            sees(root)
            tf("look", root)
            write_log(root)
            tf("look", root)
            self.assertIn("agree the story", tf("status", root))
            (root / "edl.tsv").write_text(HEAD + "\n" + ROWS, encoding="utf-8")
            self.assertIn("music: the user's own", tf("status", root))
            tf("render", root, "--size", "320x180")
            self.assertIn("draft-01-rows-1.jpg", tf("review", root))
            near = tf("review", root, "--at", "0:04")
            self.assertIn("row 1 from 0:00.0", near)
            self.assertIn("row 2 from 0:04.0", near)
            self.assertNotIn("row 4", near)
            self.assertTrue((root / "look/draft-01-at-1.jpg").is_file())
            self.assertIn("only 0:18.0 long", tf("review", root, "--at", "9:00", ok=False))

    def test_time_left(self):
        self.assertEqual(jobs.left_text(10, 5, 60), "")  # too early to say
        self.assertEqual(jobs.left_text(60, 10, 60), ", roughly 5 min left")
        self.assertEqual(jobs.left_text(60, 3, 30, after=3), ", roughly 39 min left")
        self.assertEqual(jobs.left_text(600, 30, 30, after=3), ", roughly 30 min left")
        self.assertEqual(jobs.left_text(600, 60, 60), "")

    def test_times(self):
        self.assertEqual(review.seconds("1:02.5"), 62.5)
        self.assertEqual(review.seconds("75"), 75)
        with self.assertRaises(TfError):
            review.seconds("soon")


if __name__ == "__main__":
    unittest.main()
