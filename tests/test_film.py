"""From contact sheets to a checked film, on generated media."""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_prep import clip, jpg, tf  # noqa: E402  (sets the path to the skill too)
from tflib import caption, edl, ff, film, level, look, shots, sound, verify  # noqa: E402
from tflib.project import Project, read_tsv  # noqa: E402

HEAD = "\t".join(edl.COLS)
ROWS = """phone/a b's.mp4\t0.5\t5.5\tBeach\t\t\t\tПляж|1 червня\t
phone/one.jpg\t0\t4\t\t\t\t\t\tzoom=0.3,0.6,1.4
phone/tall.jpg\t0\t4\t\t\t\tsmoothleft:0.8\t\tcollage=phone/two.jpg|phone/one.jpg
phone/pano.jpg\t0\t5\tTown\t\t\tblack\tTown\t
phone/tall.mp4\t1\t7\t\t\t0.9\tslideleft@cubic-in-out:0.6\t\tx1.5
"""


def write_log(root: pathlib.Path) -> None:
    by: dict[str, dict[str, list[int]]] = {}
    for r in read_tsv(root / "sheets/index.tsv"):
        by.setdefault(r["sheet"], {}).setdefault(r["file"], []).append(int(r["tile"]))
    for sheet, files in by.items():
        (root / "look" / sheet.replace(".jpg", ".tsv")).write_text(
            "".join(f"{min(t)}-{max(t)}\ta scene\tbeach\tgood\t{4 if f == 'phone/tall.mp4' else 3}\n" for f, t in files.items()), encoding="utf-8")


def sees(root: pathlib.Path) -> None:
    pr = Project.open(str(root))
    pr.conf["eyes"] = "ok"
    pr.save()


class Film(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(cls.tmp.name).resolve()
        m, cls.root = base / "media", base / "my film"
        clip(m / "phone/a b's.mp4", 6, ["creation_time=2021-06-01T08:00:00Z"], "testsrc2=s=640x360:r=30")
        clip(m / "phone/tall.mp4", 8, ["creation_time=2021-06-02T09:00:00Z"], "testsrc2=s=360x640:r=30")
        clip(m / "phone/spare.mp4", 3, ["creation_time=2021-06-02T09:30:00Z"], "testsrc2=s=640x360:r=30")
        jpg(m / "phone/one.jpg", (1600, 1200), "2021:06:01 10:00:00")
        jpg(m / "phone/two.jpg", (1600, 1200), "2021:06:01 10:01:00", color=(60, 200, 60))
        jpg(m / "phone/tall.jpg", (900, 1200), "2021:06:01 10:02:00", color=(60, 60, 200))
        jpg(m / "phone/pano.jpg", (4000, 900), "2021:06:02 08:00:00", color=(90, 160, 160))
        clip(base / "music.m4a", 40)
        tf("init", m, cls.root, "--title", "Test")
        tf("prep", cls.root)
        sees(cls.root)
        cls.first_look = tf("look", cls.root)
        write_log(cls.root)
        cls.looked = tf("look", cls.root)
        (cls.root / "edl.tsv").write_text(HEAD + "\n" + ROWS, encoding="utf-8")
        cls.checked = tf("check", cls.root)
        cls.said = tf("render", cls.root, "--size", "640x360", "--music", base / "music.m4a")
        cls.draft = cls.root / "drafts/draft-01.mp4"
        cls.rows = edl.load(Project.open(str(cls.root)))[0]
        cls.pics = verify.pictures(cls.draft)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_log(self):
        self.assertIn("Next: look at", self.first_look)
        self.assertIn("all ", self.looked)
        self.assertIn("compare the best", self.looked)
        good = [s for s in read_tsv(self.root / "shots.tsv") if int(s["score"]) >= 4]
        self.assertEqual({r["file"] for r in read_tsv(self.root / "sheets/best.tsv")}, {s["file"] for s in good})
        self.assertTrue((self.root / "sheets/best-01.jpg").is_file())
        shots = {s["file"]: s for s in read_tsv(self.root / "shots.tsv")}
        self.assertEqual(shots["phone/tall.mp4"]["shape"], "upright")
        self.assertEqual(shots["phone/pano.jpg"]["shape"], "panorama")
        self.assertAlmostEqual(float(shots["phone/tall.mp4"]["to"]), 8, delta=0.1)

    def test_length_and_even_pictures(self):
        # 5 + (4-1) + (4-0.8) + (5-1.6) + (4-0.6) seconds at 30 pictures
        want = 150 + 90 + 96 + 102 + 102
        self.assertEqual(edl.length(self.rows), want)
        pts = sorted(float(p["pts_time"]) for p in ff.probe(self.draft, "-select_streams", "v:0", "-show_entries", "packet=pts_time")["packets"])
        self.assertEqual(len(pts), want)
        self.assertTrue(all(abs(b - a - 1 / 30) < 0.001 for a, b in zip(pts, pts[1:])))
        self.assertIn("film: 0:18.0, 5 shots", self.checked)

    def test_black(self):
        r = self.rows[3]
        middle = self.pics[r["at"] + r["cross"] // 2].mean()
        self.assertLess(middle, 3)  # really black, not the lifted black of the colour grade
        self.assertLess(self.pics[-1].mean(), 8)
        self.assertGreater(self.pics[r["at"] - 20].mean(), 30)

    def test_verify(self):
        s = json.loads(tf("verify", self.root, "--json"))
        self.assertTrue(s["ok"], s)

    def test_times_list(self):
        t = read_tsv(self.draft.with_suffix(".tsv"))
        self.assertEqual([r["at"] for r in t], ["0:00.0", "0:04.0", "0:07.2", "0:09.6", "0:14.0"])

    def test_one_caption_renders_little(self):
        path = self.root / "edl.tsv"
        cache = self.root / "cache/640x360-draft"
        old = {p.name for p in cache.glob("*-*.*")}
        try:
            path.write_text(HEAD + "\n" + ROWS.replace("\tTown\t\n", "\tCity\t\n"), encoding="utf-8")
            tf("render", self.root, "--size", "640x360", "--only", "3-4")
        finally:
            path.write_text(HEAD + "\n" + ROWS, encoding="utf-8")
        new = {p.name.split("-")[0] for p in cache.glob("*-*.*") if p.name not in old}
        self.assertEqual(new, {"caption", "piece"})
        self.assertEqual(sum(p.name.startswith("piece-") and p.name not in old for p in cache.glob("*")), 1)
        # rows 3-4 without their outer transitions: 96 - 24 ... up to row 5
        self.assertEqual(ff.frames(self.root / "drafts/rows-3-4.mp4"), self.rows[4]["at"] - (self.rows[2]["at"] + self.rows[2]["cross"]))

    def test_horizon(self):
        self.assertIn("points", tf("horizon", self.root, "phone/pano.jpg"))
        self.assertIn("horizon=0.1,0.5|0.9,0.55", tf("horizon", self.root, "phone/pano.jpg", "0.1,0.5|0.9,0.55"))
        path = self.root / "edl.tsv"
        try:
            path.write_text(HEAD + "\nphone/pano.jpg\t0\t3" + "\t" * 6 + "horizon=0.1,0.5|0.9,0.55\n", encoding="utf-8")
            tf("render", self.root, "--size", "640x360", "--only", "1")
            path.write_text(HEAD + "\nphone/one.jpg\t0\t3" + "\t" * 6 + "horizon=0.1,0.5|0.9,0.55\n", encoding="utf-8")
            self.assertIn("panoramas only", " ".join(edl.load(Project.open(str(self.root)))[1]))
        finally:
            path.write_text(HEAD + "\n" + ROWS, encoding="utf-8")
        self.assertEqual(ff.frames(self.root / "drafts/rows-1.mp4"), 90)
        self.assertFalse(list((self.root / "cache").rglob("*.level.jpg")))

    def test_final_from_originals(self):
        tf("render", self.root, "--final", "--size", "640x360", "--only", "1-2")
        out = self.root / "final/rows-1-2.mp4"
        self.assertEqual(ff.frames(out), self.rows[2]["at"])
        v = ff.probe(out, "-show_entries", "stream=color_space,color_range,color_primaries,pix_fmt")["streams"][0]
        self.assertEqual((v["color_space"], v["color_range"], v["pix_fmt"]), ("bt709", "tv", "yuv420p"))


class Horizon(unittest.TestCase):
    def test_wave_becomes_level_and_posts_stay_upright(self):
        w, h = 3000, 700
        x = np.arange(w)
        sea = 0.5 + 0.06 * np.sin(x / w * 5)
        a = np.full((h, w), 200, np.uint8)
        a[np.arange(h)[:, None] >= (sea * h)[None]] = 40
        a[:, 1500:1510] = 120
        pts = [(u, 0.5 + 0.06 * np.sin(u * 5)) for u in np.linspace(0.05, 0.95, 7)]
        with tempfile.TemporaryDirectory() as t:
            Image.fromarray(a).convert("RGB").save(p := pathlib.Path(t, "a.png"))
            out = np.asarray(level.straighten(p, level.points("|".join(f"{u:.4f},{v:.4f}" for u, v in pts))).convert("L"))
        self.assertEqual(out.shape[1], w)
        self.assertGreater(out.shape[0], h * 0.85)
        edge = (np.delete(out, np.s_[1490:1520], 1) < 120).argmax(0)
        self.assertLess(np.ptp(edge), h * 0.01)  # it was 0.1
        self.assertLess(abs(out[:, 1502:1508].astype(int) - 120).max(), 3)
        self.assertGreater(out[[0, -1]].min(), 30)  # no empty corners

    def test_points(self):
        self.assertEqual(edl.effects("horizon=0.9,0.5|0.1,0.4")["horizon"], [(0.1, 0.4), (0.9, 0.5)])
        for bad in ("0.1,0.4", "0.1,0.4|0.1,0.5", "0,0.1|1,0.9", "0.1|0.5,0.5", "x", "0.1,0.4|2,0.4"):
            with self.assertRaises(ValueError, msg=bad):
                edl.effects("horizon=" + bad)


class Colours(unittest.TestCase):
    def test_grey_stays_grey_from_photo_and_video(self):
        """The same picture as JPEG (full range) and as video (limited range) must look the same in the film."""
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t, "m"), pathlib.Path(t, "p")
            src = "color=0x4080C0:s=640x360:r=25"
            clip(m / "v.mp4", 4, source=src, vf="scale=out_color_matrix=bt709:out_range=tv,setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709")
            from PIL import Image
            Image.new("RGB", (640, 360), (0x40, 0x80, 0xC0)).save(m / "p.jpg", quality=98)
            tf("init", m, root)
            tf("prep", root)
            tf("set", root, "grade=none")
            (root / "edl.tsv").write_text(HEAD + "\nv.mp4\t0\t3\np.jpg\t0\t4\n", encoding="utf-8")
            tf("render", root, "--final", "--size", "640x360")
            raw = subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-i", str(root / "final/film.mp4"), "-vf", "crop=100:100,format=rgb24",
                                  "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
            p = np.frombuffer(raw, np.uint8).reshape(-1, 10000, 3).mean(1)
            for i in (40, 100):  # inside the video, inside the photo
                self.assertLess(np.abs(p[i] - (0x40, 0x80, 0xC0)).max(), 8, (i, p[i]))  # rounding gives up to 6 on ARM, a wrong range 13 and more
            self.assertLess(np.abs(p[40] - p[100]).max(), 4, (p[40], p[100]))

    def test_table_gives_the_colours_of_the_filters(self):
        with tempfile.TemporaryDirectory() as t:
            def picture(name, chain):
                out = pathlib.Path(t, name + ".rgb")
                ff.ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:r=1:d=1,gblur=8", "-vf",
                          f"scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,{shots.BT709},{chain},{shots.OUT},"
                          "scale=in_color_matrix=bt709,format=rgb24", "-f", "rawvideo", str(out), cwd=t)
                return np.frombuffer(out.read_bytes(), np.uint8).astype(int)
            for name, (colour, after) in film.GRADES.items():
                if colour:
                    with self.subTest(grade=name):
                        diff = np.abs(picture("a", colour + "," + after) - picture("b", film.look(name, pathlib.Path(t))))
                        self.assertLess(diff.mean(), 1.5)
                        self.assertLess(np.percentile(diff, 99), 6)


class Rules(unittest.TestCase):
    def test_eyes(self):
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t, "m"), pathlib.Path(t, "p")
            jpg(m / "0.jpg")
            tf("init", m, root)
            tf("prep", root)
            (root / "edl.tsv").write_text(HEAD + "\n0.jpg\t0\t4\n", encoding="utf-8")
            self.assertIn("no shot log", tf("check", root))
            self.assertIn("eyes.png", tf("look", root))
            for blind in ("check", "render"):
                self.assertIn("guesswork", tf(blind, root, ok=False))
            self.assertIn("not the number", tf("look", root, "--eyes", "12", ok=False))
            (root / "sheets/eyes.png").unlink()
            with mock.patch.object(look.random, "SystemRandom", lambda: mock.Mock(randint=lambda a, b: 54321)):
                self.assertIn("eyes.png", look.eyes(Project.open(str(root))))
            self.assertNotIn("54321", (root / "project.json").read_text())
            before = (root / "sheets/eyes.png").read_bytes()
            self.assertIn("eyes.png", look.eyes(Project.open(str(root))))  # asked again: the same picture
            self.assertEqual(before, (root / "sheets/eyes.png").read_bytes())
            self.assertIn("0 of 1 sheets", tf("look", root, "--eyes", "5 4 3 2 1"))
            self.assertIn("0 of 1 sheets", tf("look", root))
            self.assertIn("no shot log", tf("check", root))

    def test_best_moments(self):
        shot = {"kind": "video", "from": "10", "to": "70", "calm": ""}
        self.assertEqual(look.moments(shot), [17.5, 32.5, 47.5, 62.5])
        self.assertEqual(look.moments(shot | {"calm": "5-22 60-61 64-90"}), [13.0, 19.0, 67.0])
        self.assertEqual(look.moments({"kind": "photo", "from": "0", "to": "0", "calm": ""}), [0.0])

    def test_generous_log(self):
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t, "m"), pathlib.Path(t, "p")
            jpg(m / "0.jpg")
            jpg(m / "1.jpg", date="2021:06:01 10:01:00")
            tf("init", m, root)
            tf("prep", root)
            sees(root)
            tf("look", root)
            with mock.patch.object(look, "FEW_S", 0):
                for score, generous in ((4, True), (3, False)):
                    (root / "look/photo-01.tsv").write_text(f"1\tx\ty\tgood\t4\n2\tx\ty\tgood\t{score}\n")
                    pr = Project.open(str(root))
                    self.assertEqual("no choice yet" in look.best(pr, look.run(pr)), generous or 0.5 > look.TOP_PART)
                    self.assertEqual(len(read_tsv(root / "sheets/best.tsv")), 1 + generous)
            self.assertNotIn("no choice yet", tf("look", root))  # too little material to say so

    def test_private_pictures(self):
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t, "m"), pathlib.Path(t, "p")
            jpg(m / "0.jpg")
            jpg(m / "1.jpg", date="2021:06:01 10:01:00")
            tf("init", m, root)
            self.assertIn("name no camera, perhaps screenshots, scans or from a messenger: 2: 1.jpg, 0.jpg", tf("scan", root))
            tf("prep", root)
            sees(root)
            tf("look", root)
            (root / "look/photo-01.tsv").write_text("1\tx\ty\tgood\t4\n2\ta passport\ty\tprivate\t4\n")
            file = next(r["file"] for r in read_tsv(root / "sheets/index.tsv") if r["tile"] == "2")
            out = tf("look", root)
            self.assertIn(f"PRIVATE? Tell the user now, before anything else, and wait for the answer:\n  {file}: a passport", out)
            self.assertNotIn(file, {r["file"] for r in read_tsv(root / "sheets/best.tsv")})
            (root / "edl.tsv").write_text(HEAD + f"\n{file}\t0\t4\n", encoding="utf-8")
            self.assertIn("logged as private (a passport)", tf("check", root, ok=False))
            self.assertIn("not logged as private", tf("look", root, "--allow", "zzz.jpg", ok=False))
            self.assertNotIn("PRIVATE?", tf("look", root, "--allow", file))
            self.assertIn("film: 0:04.0", tf("check", root))

    def test_mistakes_in_the_log(self):
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t, "m"), pathlib.Path(t, "p")
            for i in range(4):
                jpg(m / f"{i}.jpg", date=f"2021:06:01 10:0{i}:00")
            tf("init", m, root)
            tf("prep", root)
            sees(root)
            tf("look", root)
            log = root / "look/photo-01.tsv"
            log.write_text("1-2\tx\ty\tgood\t3\n2\tx\ty\tnice\t9\n7\tx\ty\tgood\t1\n3\tonly three\n")
            out = tf("look", root, ok=False)
            for part in ("tile 2 is already in line 1", "'nice'", "'9'", "no tile 7", "columns instead of 5",
                         "tiles without a line: 3, 4"):
                self.assertIn(part, out)
            self.assertFalse((root / "shots.tsv").exists())
            log.write_text("1-3\tx\ty\tgood\t3\n4\tx\ty\tdark\t2\n")
            tf("look", root)
            self.assertEqual([s["file"] for s in read_tsv(root / "shots.tsv")], ["0.jpg", "1.jpg", "2.jpg", "3.jpg"])
            bad = HEAD + "\n0.jpg\t0\t4\t\t\t2\n9.jpg\t0\t4\n1.jpg\t0\t1\n2.jpg\t0\t4\t\t\t\tzip\n3.jpg\t0\t4\t\t\t\t\t漢\n"
            (root / "edl.tsv").write_text(bad, encoding="utf-8")
            out = tf("check", root, ok=False)
            for part in ("sound must be", "no file '9.jpg'", "unknown transition 'zip'", "the caption font has no '漢'"):
                self.assertIn(part, out)
            (root / "edl.tsv").write_text(HEAD + "\n0.jpg\t0\t4\n1.jpg\t0\t1\n3.jpg\t0\t4\n", encoding="utf-8")
            self.assertIn("too short for its transitions", tf("check", root, ok=False))
            (root / "edl.tsv").write_text(HEAD + "\n0.jpg\t0\t4\n3.jpg\t0\t4\n", encoding="utf-8")
            self.assertIn("logged as dark", tf("check", root))
            tf("exclude", root, "3.jpg")
            tf("prep", root)
            self.assertIn("'3.jpg' is excluded", tf("check", root, ok=False))

    def test_verify_finds_damage(self):
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t, "m"), pathlib.Path(t, "p")
            jpg(m / "0.jpg", date="2021:06:01 10:00:00")
            tf("init", m, root)
            tf("prep", root)
            (root / "drafts").mkdir()
            f = root / "drafts/draft-01.mp4"
            clip(f, 8, source="color=gray:s=320x180:r=30",
                 vf="drawbox=c=white:t=fill:enable='between(n,60,61)',drawbox=c=black:t=fill:enable='between(n,120,150)'")
            out = tf("verify", root, ok=False)
            self.assertIn("flashes at 0:02.0", out)
            self.assertIn("black picture at 0:04.0", out)
            clip(f, 8, source="testsrc2=s=320x180:r=30", vf="select='not(between(n,100,110))'")
            self.assertIn("lost pictures", tf("verify", root, ok=False))

    def test_fonts(self):
        self.assertEqual(caption.missing("Skógafoss Þingvellir Київ ęłż | 5 €"), "")
        self.assertEqual(caption.missing("a漢b"), "漢")

    def test_music_goes_down_under_speech(self):
        rows = [{"at": 0, "frames": 100, "sound": None, "wav": "x"}, {"at": 100, "frames": 100, "sound": 0.9, "wav": "x"},
                {"at": 200, "frames": 100, "sound": 0.9, "wav": None}]
        d = sound.ducking(rows, 25, 300)
        self.assertEqual(len(d), 301)
        self.assertAlmostEqual(d[50], 1)
        self.assertAlmostEqual(d[150], sound.DUCK)
        self.assertAlmostEqual(d[260], 1)  # a silent clip needs no room

    def test_names(self):
        self.assertIn("fade", ff.transitions())
        self.assertIn("slideleft", edl.expressions(edl.GL))
        self.assertEqual(edl.transition("black"), ("fadeblack", 1.6))
        for bad in ("nothing", "fade:x", "fade@nothing"):
            with self.assertRaises(ValueError):
                edl.transition(bad)
        self.assertEqual(set(film.GRADES), {"none", "balanced", "nostalgic", "vivid"})


if __name__ == "__main__":
    unittest.main()
