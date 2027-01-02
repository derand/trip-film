"""First steps of a film on generated media: doctor, init, scan, exclude, prep, status."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

SKILL = pathlib.Path(__file__).resolve().parents[1] / "skills/trip-film"
sys.path.insert(0, str(SKILL / "scripts"))
from tflib import calm, ff, scan, sheets  # noqa: E402
from tflib.project import Project, TfError, read_tsv  # noqa: E402


def tf(*args, ok=True) -> str:
    r = subprocess.run([sys.executable, str(SKILL / "scripts/tf.py"), *map(str, args)], capture_output=True, text=True,
                       env=os.environ | {"TZ": "Europe/Paris"})
    if ok and r.returncode:
        raise AssertionError(f"{args}: exit {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r.stdout + r.stderr


def jpg(path, size=(800, 600), date=None, gps=None, orient=1, color=(200, 60, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, color)
    im.paste((255, 255, 255), (0, 0, size[0] // 4, size[1] // 4))  # a white corner shows which way is up
    e = Image.Exif()
    e[0x0112] = orient
    if date:
        e.get_ifd(0x8769)[36867] = date
    if gps:
        dms = lambda v: (int(abs(v)), int(abs(v) * 60 % 60), round(abs(v) * 3600 % 60, 3))
        e.get_ifd(0x8825).update({1: "N" if gps[0] >= 0 else "S", 2: dms(gps[0]), 3: "E" if gps[1] >= 0 else "W", 4: dms(gps[1])})
    im.save(path, exif=e)


def clip(path, seconds, tags=(), source="testsrc2=s=640x360:r=25", vf="null"):
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = [x for t in tags for x in ("-metadata", t)]
    ff.ffmpeg("-f", "lavfi", "-i", source, "-f", "lavfi", "-i", "sine=440", "-t", str(seconds), "-vf", vf, "-c:v", "libx264",
              "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "use_metadata_tags", *meta, str(path))


class Trip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = pathlib.Path(cls.tmp.name).resolve()
        cls.media, cls.root = cls.base / "Моя подорож 2021", cls.base / "film"
        m = cls.media
        jpg(m / "phone/IMG_1.JPG", date="2021:06:01 10:00:00", gps=(-33.5, 18.25))
        jpg(m / "friend/IMG_1.JPG", date="2021:06:01 10:05:00", color=(60, 60, 200))
        jpg(m / "phone/IMG_2.jpg", date="2021:06:01 11:00:00", orient=6, gps=(0, 0))
        jpg(m / "phone/pano.jpg", size=(3000, 700), date="2021:06:02 09:00:00")
        jpg(m / "phone/viber_2021-06-03_16-53-13.jpg")
        jpg(m / "phone/private/passport.jpg", date="2021:06:01 12:00:00")
        Image.new("RGBA", (300, 200), (0, 0, 0, 0)).save(m / "phone/drawing.png")
        (m / "phone/broken.jpg").write_bytes(b"not a photo")
        (m / "phone/notes.txt").write_text("x")
        (m / "phone/._IMG_1.JPG").write_bytes(b"apple double")
        clip(m / "phone/IMG_1.MOV", 2)  # live photo
        clip(m / "phone/вид з гори.mov", 4, ["com.apple.quicktime.creationdate=2021-06-01T13:00:00+0300",
                                            "com.apple.quicktime.location.ISO6709=-33.5000+018.2500+012/"])
        clip(m / "cam/clip.mp4", 3, ["creation_time=2021-06-01T11:00:00Z"])
        clip(m / "cam/old.mp4", 3, ["creation_time=2020-01-10T11:00:00Z"])
        clip(m / "drone/DJI_0001.MP4", 125, ["creation_time=2021-06-02T08:00:00Z"], "color=gray:s=320x180:r=5")
        tf("init", m, cls.root, "--language", "uk")
        cls.before = cls.listing()
        tf("exclude", cls.root, "phone/private")
        cls.scan = json.loads(tf("scan", cls.root, "--json"))
        cls.rows = {r["file"]: r for r in read_tsv(cls.root / "media.tsv")}
        cls.out = tf("prep", cls.root)
        cls.index = read_tsv(cls.root / "sheets/index.tsv")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def listing(cls):
        return sorted((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in cls.media.rglob("*"))

    def test_media_untouched(self):
        self.assertEqual(self.before, self.listing())

    def test_counts(self):
        s = self.scan
        self.assertEqual((s["photos"], s["videos"], s["live_photo_parts"], s["excluded"]), (6, 4, 1, 1))
        self.assertEqual(list(s["broken"]), ["phone/broken.jpg"])
        self.assertEqual(s["other_files"], {".txt": 1})

    def test_dates(self):
        d = {f: r["date"] for f, r in self.rows.items()}
        self.assertEqual(d["phone/IMG_1.JPG"], "2021-06-01T10:00:00")
        self.assertEqual(d["phone/вид з гори.mov"], "2021-06-01T13:00:00")
        self.assertEqual(d["cam/clip.mp4"], "2021-06-01T14:00:00")  # UTC moved by the phone's +3
        self.assertEqual(d["cam/old.mp4"], "2020-01-10T12:00:00")   # nothing near: this computer's zone (Paris)
        self.assertEqual(d["drone/DJI_0001.MP4"], "2021-06-02T08:00:00")
        self.assertEqual(d["phone/viber_2021-06-03_16-53-13.jpg"], "2021-06-03T16:53:13")
        self.assertEqual(d["phone/drawing.png"], "")

    def test_positions(self):
        for f in ("phone/IMG_1.JPG", "phone/вид з гори.mov"):
            self.assertEqual((self.rows[f]["lat"], self.rows[f]["lon"]), ("-33.500000", "18.250000"))
        self.assertEqual(self.rows["phone/IMG_2.jpg"]["lat"], "")  # 0,0 is no position

    def test_copies(self):
        ph = self.root / "photos"
        with Image.open(ph / "phone/IMG_2.jpg.jpg") as im:
            self.assertEqual(im.size, (600, 800))
            self.assertGreater(min(im.getpixel((590, 10))), 240)  # turned clockwise: the white corner is top right
            self.assertFalse(im.getexif())
        with Image.open(ph / "phone/IMG_1.JPG.jpg") as a, Image.open(ph / "friend/IMG_1.JPG.jpg") as b:
            self.assertNotEqual(a.getpixel((700, 500)), b.getpixel((700, 500)))  # same name, both kept
        with Image.open(ph / "phone/drawing.png.jpg") as im:
            self.assertGreater(min(im.getpixel((5, 5))), 250)
        info = ff.probe(self.root / "proxy/phone/вид з гори.mov.mp4", "-show_entries", "format_tags:stream=height,r_frame_rate")
        self.assertNotIn("33.5", json.dumps(info))
        self.assertEqual((info["streams"][0]["height"], info["streams"][0]["r_frame_rate"]), (360, "30/1"))

    def test_every_file_on_a_sheet(self):
        ok = {f for f, r in self.rows.items() if r["state"] == "ok"}
        self.assertEqual({r["file"] for r in self.index}, ok)
        for r in self.index:
            self.assertTrue((self.root / "sheets" / r["sheet"]).is_file())
        self.assertEqual({r["sheet"] for r in self.index if r["file"] == "phone/pano.jpg"}, {"pano-01.jpg"})
        flight = [float(r["second"]) for r in self.index if r["file"].startswith("drone")]
        self.assertEqual(flight[:3], [0, 5, 10])
        self.assertGreaterEqual(flight[-1], 120)
        with Image.open(self.root / "sheets/long-01.jpg") as im:
            self.assertEqual(im.width, sheets.WIDTH)

    def test_status_and_second_run(self):
        s = json.loads(tf("status", self.root, "--json"))
        self.assertEqual([k for k, v in s["steps"].items() if v], ["scan", "prep"])
        old = {p: p.stat().st_mtime_ns for p in self.root.rglob("*.jpg")} | {p: p.stat().st_mtime_ns for p in self.root.rglob("*.mp4")}
        again = tf("prep", self.root)
        self.assertNotIn("videos (small copies)", again)
        self.assertEqual(old, {p: p.stat().st_mtime_ns for p in old})


class Excluding(unittest.TestCase):
    def test_late_exclusion_removes_every_trace(self):
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t, "m"), pathlib.Path(t, "p")
            jpg(m / "a.jpg", date="2021:06:01 10:00:00")
            jpg(m / "b.jpg", date="2021:06:01 11:00:00")
            tf("init", m, root)
            tf("prep", root)
            self.assertIn("no file matches", tf("exclude", root, "c.jpg", ok=False))
            tf("exclude", root, "b.jpg")
            self.assertFalse((root / "photos/b.jpg.jpg").exists())
            self.assertFalse((root / "sheets").exists())
            self.assertIn("next: scan", tf("status", root))
            tf("prep", root)
            self.assertEqual([r["file"] for r in read_tsv(root / "sheets/index.tsv")], ["a.jpg"])
            tf("exclude", root, "b.jpg", "--remove")
            tf("prep", root)
            self.assertEqual(len(read_tsv(root / "sheets/index.tsv")), 2)


class Memory(unittest.TestCase):
    def test_killed_files_are_tried_again_alone(self):
        from unittest import mock
        from tflib import prep
        calls, real = [], prep.photo

        def flaky(src, dst, orient):
            calls.append(src.name)
            if calls.count(src.name) == 1 and src.name == "a.jpg":
                raise ff.Killed("stopped")
            real(src, dst, orient)

        with tempfile.TemporaryDirectory() as t, mock.patch.object(prep, "photo", flaky):
            m = pathlib.Path(t, "m")
            jpg(m / "a.jpg", date="2021:06:01 10:00:00")
            jpg(m / "b.jpg", date="2021:06:01 11:00:00")
            self.assertEqual(prep.run(Project.create(str(m), t + "/p", "", "en", 0), 2), 0)  # 2: one worker has no "alone" to fall back to
        self.assertEqual(sorted(calls), ["a.jpg", "a.jpg", "b.jpg"])


class Busy(unittest.TestCase):
    def test_only_one_at_a_time(self):
        from tflib import jobs
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t, "m"), pathlib.Path(t, "p")
            jpg(m / "a.jpg", date="2021:06:01 10:00:00")
            tf("init", m, root)
            pr = Project.open(str(root))
            self.assertEqual(jobs.running(pr), "")
            with jobs.alone(pr, "prep"):
                self.assertIn("still at work in this project: prep, since", tf("prep", root, ok=False))
                self.assertIn("next: wait", tf("status", root))
                self.assertIn("wait for: prep", tf("look", root, ok=False))
            self.assertEqual(jobs.running(pr), "")
            tf("prep", root)
            self.assertNotIn("next: wait", tf("status", root))


class Rules(unittest.TestCase):
    def test_project_place(self):
        with tempfile.TemporaryDirectory() as t:
            m = pathlib.Path(t, "m")
            m.mkdir()
            for bad in (m, m / "film", pathlib.Path(t)):
                with self.assertRaises(TfError):
                    Project.create(str(m), str(bad), "", "en", 0)

    def test_calm(self):
        with tempfile.TemporaryDirectory() as t:
            still, spin = pathlib.Path(t, "still.mp4"), pathlib.Path(t, "pan.mp4")
            noise = "nullsrc=s=960x360:r=25,geq=lum='128+100*sin(X/9+Y/23)*cos(X/31-Y/7)':cb=128:cr=128"
            clip(still, 6, source=noise, vf="crop=640:360:20+t*4:0")
            clip(spin, 6, source=noise, vf="crop=640:360:160+150*sin(t*4):0")
            (a, z, _), = calm.spans(still)[0]
            self.assertGreater(z - a, 5)
            self.assertEqual(calm.spans(spin)[0], [])

    def test_file_name_dates(self):
        d = lambda n: scan.name_date(pathlib.Path(n))[0]
        self.assertEqual(d("PXL_20230704_101112345.jpg"), "2023-07-04T10:11:12")
        self.assertEqual(d("IMG-20230704-WA0001.jpg"), "2023-07-04T00:00:00")
        self.assertEqual(d("1643060010668.jpeg"), "")
        self.assertEqual(d("IMG_20239904.jpg"), "")

    def test_matroska_position(self):
        from tflib import scan
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t, "a.mkv")
            clip(p, 1, ["creation_time=2021-06-01T11:00:00Z", "location=+59.19053+025.52730/"])
            r = scan.video(p)
            self.assertEqual((r["lat"], r["lon"], r["date"]), ("59.190530", "25.527300", "2021-06-01T11:00:00"))

    def test_doctor(self):
        s = json.loads(tf("doctor", "--json"))
        self.assertTrue(s["ready"], s)
        old = os.environ.pop("TF_FFMPEG", None)
        try:
            os.environ["TF_FFMPEG"] = "/nonexistent/ffmpeg"
            out = tf("doctor", ok=False)
            self.assertIn("NO  ffmpeg: missing", out)
            self.assertIn("not ready", out)
        finally:
            os.environ.pop("TF_FFMPEG")
            if old:
                os.environ["TF_FFMPEG"] = old


if __name__ == "__main__":
    unittest.main()
