"""Places, roads, route and maps, on made-up trips. Nothing here uses the network."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_prep import jpg, tf  # noqa: E402  (sets the path to the skill too)
from tflib import edl, ff, geo, maps  # noqa: E402
from tflib.project import Project, read_tsv, write_tsv  # noqa: E402
from tflib.scan import COLS  # noqa: E402

# time, lat, lon: a town, a flight, an island with three stops, one position left over from the town before
TRIP = [("2021-06-01T08:00:00", 50.00, 20.00), ("2021-06-01T08:10:00", 50.001, 20.001), ("2021-06-01T20:00:00", 35.30, 25.10),
        ("2021-06-02T09:00:00", 35.301, 25.101), ("2021-06-02T09:30:00", 50.00, 20.00), ("2021-06-02T10:00:00", 35.30, 25.10),
        ("2021-06-02T12:00:00", 35.20, 25.70), ("2021-06-03T12:00:00", 35.00, 25.75)]


def project(root: pathlib.Path, trip) -> Project:
    (root / "media").mkdir(parents=True)
    pr = Project.create(str(root / "media"), str(root / "film"), "Test", "en", 0)
    pr.conf["fps"] = 25
    pr.save()
    write_tsv(pr.table, COLS, [{"file": f"{i}.jpg", "kind": "photo", "date": t, "lat": la, "lon": lo, "state": "ok", "seconds": 0,
                                "width": 40, "height": 30} for i, (t, la, lo) in enumerate(trip)])
    return pr


def osm(*ways) -> bytes:
    return json.dumps({"elements": [{"type": "way", "tags": {"highway": k}, "geometry": [{"lat": a, "lon": o} for a, o in w]}
                                    for k, w in ways]}).encode()


# from the first island stop to the second by a detour in the north; a lone piece of road near the third
ROADS = osm(("primary", [(35.30, 25.10), (35.40, 25.10), (35.40, 25.40)]), ("primary_link", [(35.40, 25.40), (35.40, 25.70)]),
            ("secondary", [(35.40, 25.70), (35.20, 25.70)]), ("primary", [(35.0, 25.75), (35.001, 25.75)]), ("footway", [(35.3, 25.1), (35.2, 25.7)]))


class Places(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pr = project(pathlib.Path(self.tmp.name).resolve(), TRIP)

    def test_stops(self):
        rows = geo.find(self.pr)
        self.assertEqual([r["files"] for r in rows], ["2", "3", "1", "1"])  # the lone wrong position is gone
        self.assertIn("a flight?", geo.text(self.pr, rows))
        rows[1]["name"] = "Island"
        write_tsv(self.pr.root / "places.tsv", geo.COLS, rows)
        self.assertEqual(geo.find(self.pr)[1]["name"], "Island")  # names stay

    def test_position_astray(self):
        """One photo 6 km off a walk and back six minutes later is asked about; a slow trip there and back is not."""
        walk = lambda back: [("2021-06-01T11:30:00", 46.10, 30.10), ("2021-06-01T12:27:00", 46.10, 30.02),  # noqa: E731
                             (f"2021-06-01T{back}:00", 46.115, 30.10), ("2021-06-01T15:00:00", 46.13, 30.10)]
        for back, lost in (("12:33", {1}), ("13:30", set())):
            with tempfile.TemporaryDirectory() as t:
                pr = project(pathlib.Path(t).resolve(), walk(back))
                rows = geo.find(pr)
                self.assertEqual(geo.astray(rows), lost)
                self.assertEqual("a wrong position?" in geo.text(pr, rows), bool(lost))

    def test_nothing_is_sent_without_consent(self):
        geo.find(self.pr)
        old, geo.fetch = geo.fetch, lambda q: self.fail("asked the server")
        try:
            said = geo.roads(self.pr)
            self.assertIn("ask the user", said)
            self.assertEqual([p.name for p in self.pr.root.glob("map/*")], [])
        finally:
            geo.fetch = old

    def test_what_is_sent(self):
        geo.find(self.pr)
        (r,) = geo.regions(self.pr)  # the town is a single place: no roads needed there
        b = r["ask"]
        q = geo.query(b)
        self.assertLessEqual(b[0], 34.95)
        self.assertGreater((b[3] - b[1]) * 0.82 / (b[2] - b[0]), 1.35)  # as wide as the picture, so no empty strip beside the roads
        for exact in ("35.301", "25.101", "50.0", "jpg", "2021"):
            self.assertNotIn(exact, q)
        self.assertIn('way[highway~"^(motorway|', q)
        self.assertIn(",179.0,-16.0,180.0);", geo.query((-19, 179.0, -16, 181.0)))
        self.assertIn(",-180.0,-16.0,-179.0);", geo.query((-19, 179.0, -16, 181.0)))

    def test_route(self):
        geo.find(self.pr)
        saved = pathlib.Path(self.tmp.name, "osm.json")
        saved.write_bytes(ROADS)
        self.assertIn("1 by air", geo.roads(self.pr, file=str(saved)))
        r = geo.route(self.pr)
        self.assertEqual([k for _, _, k in r["legs"]], ["line", "air", "road", "line"])
        a, b = r["pins"][2], r["pins"][3]
        self.assertGreater(max(p[1] for p in r["points"][a:b + 1]), 35.39)  # by the road, not over the footway
        self.assertAlmostEqual(r["km"], 11 + 54.5 + 22 + 22.7, delta=1)
        rows = read_tsv(self.pr.root / "places.tsv")
        rows[0]["hide"] = "yes"
        write_tsv(self.pr.root / "places.tsv", geo.COLS, rows)
        r = geo.route(self.pr)
        self.assertNotIn(1, r["pins"])
        self.assertLess(max(p[1] for p in r["points"]), 36)  # a hidden home is nowhere in the route

    def test_how_they_went(self):
        rows = [{"place": 1, "name": "A", "lat": 48.40, "lon": 10.20}, {"place": 2, "name": "B", "lat": 48.40, "lon": 10.26, "how": "walk"}]
        ways = [("primary", [(48.40, 10.20), (48.47, 10.20), (48.47, 10.26), (48.40, 10.26)])]
        track = ("track", [(48.40, 10.20), (48.405, 10.23), (48.40, 10.26)])
        saved = pathlib.Path(self.tmp.name, "osm.json")
        for how, found, kind, top in (("", ways + [track], "road", 48.47), ("walk", ways + [track], "road", 48.405),
                                      ("walk", ways, "line", 48.4), ("straight", ways + [track], "line", 48.4)):
            rows[1]["how"] = how
            write_tsv(self.pr.root / "places.tsv", geo.COLS, rows)
            for old in self.pr.root.glob("map/*"):
                old.unlink()
            saved.write_bytes(osm(*found))
            geo.roads(self.pr, file=str(saved))
            r = geo.route(self.pr)
            self.assertEqual(r["legs"][-1][2], kind, how)
            self.assertAlmostEqual(max(p[1] for p in r["points"]), top, places=3)
        rows[1]["how"] = "bike"
        write_tsv(self.pr.root / "places.tsv", geo.COLS, rows)
        with self.assertRaisesRegex(Exception, "road, walk or straight"):
            geo.places(self.pr)

    def test_old_roads_get_water(self):
        write_tsv(self.pr.root / "places.tsv", geo.COLS, [{"place": 1, "lat": 48.40, "lon": 10.20}, {"place": 2, "lat": 48.40, "lon": 10.26}])
        b = geo.regions(self.pr)[0]["ask"]
        geo.write_roads(geo.cache(self.pr, b), {"primary": [[(1020000, 4840000), (1026000, 4840000)]]})
        self.assertIn("ask the user", geo.roads(self.pr))
        self.assertEqual(geo.route(self.pr)["legs"][-1][2], "road")  # until then the old file is good
        self.assertIn("relation[natural=water](", geo.query(b))
        self.assertNotIn("water", geo.query((30, 20, 34, 26)))

    def test_closing_map_holds_the_detours(self):
        write_tsv(self.pr.root / "places.tsv", geo.COLS, [{"place": 1, "name": "A", "lat": 48.40, "lon": 10.20},
                                                          {"place": 2, "name": "B", "lat": 48.40, "lon": 10.26}])
        saved = pathlib.Path(self.tmp.name, "osm.json")
        saved.write_bytes(osm(("primary", [(48.40, 10.20), (48.47, 10.20), (48.47, 10.26), (48.40, 10.26)]),
                              ("residential", [(48.40, 10.20), (48.401, 10.20)])))
        geo.roads(self.pr, file=str(saved))
        trip = maps.Trip(self.pr)
        north = maps.merc(10.2, 48.47)[1]
        top = lambda v: v[1] + v[2] / 2
        self.assertLess(top(trip.region(1, 1.07)), north)
        self.assertGreater(top(trip.region(1, 1.07, ways=True)), north)

    def test_places_by_hand(self):
        write_tsv(self.pr.root / "places.tsv", geo.COLS, [{"place": 1, "name": "A", "lat": -17, "lon": 178},
                                                         {"place": 2, "name": "B", "lat": -18, "lon": -179}])
        t = maps.Trip(self.pr)
        self.assertLess(np.ptp(t.pts[:, 0]), np.radians(4))  # the short way over the date line


class Drawing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pr = project(pathlib.Path(cls.tmp.name).resolve(), TRIP)
        rows = geo.find(cls.pr)
        for r, n in zip(rows, "ABCD"):
            r["name"] = n
        write_tsv(cls.pr.root / "places.tsv", geo.COLS, rows)
        cls.trip = maps.Trip(cls.pr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_choose(self):
        self.assertEqual(maps.choose([1, 2, 5], "5"), (2, 5, True))
        self.assertEqual(maps.choose([1, 2, 5], "1"), (1, 1, True))
        self.assertEqual(maps.choose([1, 2, 5], "all"), (1, 5, False))
        for bad in ("3", "5-1", "x", "1-"):
            with self.assertRaises(ValueError, msg=bad):
                maps.choose([1, 2, 5], bad)

    def test_ring_is_cut_at_the_picture(self):
        p = maps.clip_ring(np.array([[-100, -100], [300, -100], [300, 50], [-100, 50]], float), 200, 100)
        self.assertEqual((p.min(0).tolist(), p.max(0).tolist()), ([0, 0], [200, 50]))

    def test_coast(self):
        box = (0.0, 0.0, 10.0, 10.0)
        size = lambda p: abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))) / 2
        # the land is to the left: a coast to the north has it in the west
        (ring, land), = maps.seas([[(4, -5), (4, 5)], [(4, 5), (4, 15)]], box)
        self.assertEqual((size(ring), land), (60, False))
        (ring, _), = maps.seas([[(4, 15), (4, 5)], [(4, 5), (4, -5)]], box)
        self.assertEqual(size(ring), 40)
        two = maps.seas([[(2, -5), (2, 15)], [(8, 15), (8, -5)]], box)  # a strait
        self.assertEqual([size(r) for r, _ in two], [60])
        two = maps.seas([[(2, 15), (2, -5)], [(8, -5), (8, 15)]], box)  # a tongue of land
        self.assertEqual(sorted(size(r) for r, _ in two), [20, 20])
        isle = [(4, 4), (6, 4), (6, 6), (4, 6), (4, 4)]
        self.assertEqual(sorted((size(r), land) for r, land in maps.seas([isle], box)), [(4, True), (100, False)])
        self.assertEqual(maps.seas([], box), [])
        self.assertIsNone(maps.seas([[(4, -5), (4, 5)]], box))  # ends in the middle of nowhere

    def test_real_water(self):
        ring = lambda w, s, e, n: [{"lon": x, "lat": y} for x, y in ((w, s), (e, s), (e, n), (w, n), (w, s))]
        found = [{"type": "relation", "tags": {"natural": "water"}, "members": [
                     {"type": "way", "role": "outer", "geometry": ring(10.22, 48.36, 10.28, 48.44)[:3]},
                     {"type": "way", "role": "outer", "geometry": ring(10.22, 48.36, 10.28, 48.44)[2:]},
                     {"type": "way", "role": "inner", "geometry": ring(10.24, 48.38, 10.26, 48.42)}]},
                 {"type": "way", "tags": {"waterway": "river"}, "geometry": [{"lon": 10.15, "lat": 48.3}, {"lon": 10.15, "lat": 48.5}]}]
        d = geo.compact(json.dumps({"elements": found}).encode())
        self.assertEqual([len(d[k]) for k in ("water", "hole", "river", "coast")], [1, 1, 1, 0])
        old, self.trip.water = self.trip.water, [maps.Water({"box": (48.3, 10.1, 48.5, 10.4)} | d)]
        try:
            pic = maps.Picture(self.trip, (320, 180), 0.17)
            x, y = maps.merc(10.25, 48.4)
            v = (float(x), float(y), 0.0045)
            im = pic.ground(v)
            at = lambda lon, lat: im.getpixel(tuple(int(c) for c in pic.px(np.array(maps.merc(lon, lat)).ravel(), v)))
            self.assertEqual(at(10.25, 48.4), maps.LAND)  # the island
            self.assertEqual(at(10.23, 48.4), maps.LIGHT["shoal"])
            self.assertEqual(at(10.29, 48.4), maps.LAND)
            self.assertNotEqual(at(10.15, 48.4), maps.LAND)  # the river
        finally:
            self.trip.water = old

    def test_land_and_sea(self):
        pic = maps.Picture(self.trip, (320, 180), 0.17)
        x, y = maps.merc(25.0, 35.2)
        im = np.asarray(pic.ground((float(x), float(y), 0.06)))
        self.assertEqual(tuple(im[180, 320]), maps.LAND)  # Crete
        self.assertEqual(tuple(im[5, 320]), maps.SEA)
        for lon in (179.5, -180.5):  # Fiji from both sides of the date line
            x, y = maps.merc(lon, -17)
            im = np.asarray(pic.ground((float(x), float(y), 0.1)))
            self.assertGreater((im == maps.LAND).all(-1).mean(), 0.02)

    def test_landing_shows_the_whole_island_first(self):
        views, old = [], maps.Picture.ground
        maps.Picture.ground = lambda pic, v: views.append(v) or old(pic, v)
        try:
            list(maps.frames(self.trip, "2", 100, 10, (320, 180), 0.17))
        finally:
            maps.Picture.ground = old
        west, east = maps.merc(23.55, 35)[0], maps.merc(26.3, 35)[0]  # Crete is much wider than the stops on it
        half = lambda v: v[2] * 320 / 180 / 2
        seen = [v[0] - half(v) < west and v[0] + half(v) > east for v in views]
        still = [a == b for a, b in zip(views, views[1:])]
        self.assertTrue(any(s and k for s, k in zip(seen, still)))  # the camera rests over the island
        self.assertFalse(seen[-1])
        np.testing.assert_allclose(views[-1][:2], self.trip.at(2), atol=1e-6)
        zoom = np.log([v[2] for v in views])
        self.assertLess(np.abs(np.diff(zoom, 2)).max(), 0.12)  # no jerk

    def test_faint_text(self):
        pic = maps.Picture(self.trip, (320, 180), 0.5)
        for k in (0, 0.4, 1):
            im = maps.Image.new("RGB", (200, 60))
            pic.write(im, (20, 10), "Text", pic.big, (255, 255, 255), k)
            self.assertAlmostEqual(np.asarray(im).max(), 255 * k, delta=2)

    def test_frames(self):
        for spec in ("1", "2", "3", "all", "2-4"):
            ims = [np.asarray(i) for i in maps.frames(self.trip, spec, 30, 10, (320, 180), 0.17)]
            self.assertEqual((len(ims), ims[0].shape), (30, (180, 320, 3)))
            self.assertGreater(abs(ims[0].astype(int) - ims[-1]).mean(), 0.3, spec)
            self.assertTrue(((ims[-1][..., 0] > 200) & (ims[-1][..., 2] < 90)).any(), spec)  # a pin or the route


class InTheFilm(unittest.TestCase):
    @staticmethod
    def picture(film, second):
        raw = subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-ss", str(second), "-i", str(film), "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.uint8).reshape(360, 640).astype(float)

    def test_map_row_and_small_map(self):
        with tempfile.TemporaryDirectory() as t:
            m, root = pathlib.Path(t).resolve() / "m", pathlib.Path(t).resolve() / "p"
            jpg(m / "a.jpg", (1600, 900), "2021:06:01 10:00:00", color=(40, 90, 40))
            jpg(m / "b.jpg", (1600, 900), "2021:06:01 11:00:00", color=(40, 90, 40))
            tf("init", m, root)
            tf("prep", root)
            write_tsv(root / "places.tsv", geo.COLS, [{"place": 1, "name": "A", "lat": 35.3, "lon": 25.1},
                                                     {"place": 2, "name": "B", "lat": 35.2, "lon": 25.7}])
            e = root / "edl.tsv"
            head = "\t".join(edl.COLS) + "\n"
            e.write_text(head + "map:all\t0\t5\tOne" + "\t" * 5 + "\na.jpg\t0\t7" + "\t" * 6 + "map=2\n", encoding="utf-8")
            tf("render", root, "--size", "640x360")
            film = root / "drafts/draft-01.mp4"
            self.assertEqual(ff.frames(film), 150 + 210 - 30)
            p = self.picture(film, 7.5)
            self.assertGreater(p[40:100, 480:600].mean() - p[200:300, 40:160].mean(), 25)  # the card lies on the dark picture
            (root / "stats.tsv").write_text("km\tkm\n1234\tsteps\ncredit\tMusic: nobody\n", encoding="utf-8")
            self.assertIn("places with a name", tf("stats", root))
            e.write_text(head + "a.jpg\t0\t3" + "\t" * 7 + "\nstats\t0\t5" + "\t" * 5 + "Trip|two days\t\n", encoding="utf-8")
            tf("render", root, "--size", "640x360")
            p = self.picture(root / "drafts/draft-02.mp4", 4.7)
            self.assertGreater((p[30:330, 420:620] > 180).sum(), 300)  # headline and numbers
            self.assertEqual(maps.credits(Project.open(str(root))), ["Music: nobody"])
            e.write_text(head + "a.jpg\t0\t5" + "\t" * 5 + "B\tpin=2\nb.jpg\t0\t3" + "\t" * 7 + "\nstats\t0\t4" + "\t" * 7
                         + "\ncredits\t0\t5" + "\t" * 5 + "Thanks\t\n", encoding="utf-8")
            tf("render", root, "--size", "640x360")
            film = root / "drafts/draft-03.mp4"
            corner = lambda p: p[40:100, 480:600].mean() - p[200:300, 40:160].mean()
            self.assertGreater(corner(self.picture(film, 2.5)), 25)
            self.assertLess(corner(self.picture(film, 5.5)), 10)  # gone with the caption
            self.assertEqual((self.picture(film, 8)[320:] > 120).sum(), 0)  # no small credits on the numbers then
            p = self.picture(film, 11.5)
            self.assertGreater((p[60:300, 100:540] > 180).sum(), 400)
            for fx, why in (("pin=9", "no visible place 9"), ("pin=x", "not understood"), ("pin=2;map=2", "same corner")):
                e.write_text(head + "a.jpg\t0\t7" + "\t" * 6 + fx + "\n", encoding="utf-8")
                self.assertIn(why, " ".join(edl.load(Project.open(str(root)))[1]))
            e.write_text(head + "stats\t0\t5" + "\t" * 7 + "\n", encoding="utf-8")
            (root / "stats.tsv").write_text("7 days\n", encoding="utf-8")
            self.assertIn("stats.tsv, line 1", " ".join(edl.load(Project.open(str(root)))[1]))
            for bad, why in (("map:3\t0\t5", "no visible place 3"), ("map:\t0\t5", "map row is"), ("map:all\t0\t2", "at least 4 s")):
                e.write_text(head + bad + "\t" * 6 + "\n", encoding="utf-8")
                self.assertIn(why, " ".join(edl.load(Project.open(str(root)))[1]))
            write_tsv(root / "places.tsv", geo.COLS, [{"place": n, "name": n, "lat": 35.3, "lon": lon}
                                                     for n, lon in ((1, 25.1), (2, 25.7), (3, 25.73))])
            rows = "a.jpg\t0\t7" + "\t" * 6 + "map=2\n" + "b.jpg\t0\t7" + "\t" * 6 + "{}\n"
            for second, said in (("", []), ("map=2", ["after the map before"]), ("map=3", ["side by side", "after the map before"])):
                e.write_text(head + rows.format(second), encoding="utf-8")
                remarks = [x for x in edl.load(Project.open(str(root)))[2] if "small map" in x]
                self.assertEqual(len(remarks), len(said), remarks)
                for x, y in zip(remarks, said):
                    self.assertIn(y, x)
            e.write_text(head + "a.jpg\t0\t3" + "\t" * 6 + "map=2\n", encoding="utf-8")
            self.assertIn("too short for its small map", " ".join(edl.load(Project.open(str(root)))[1]))


if __name__ == "__main__":
    unittest.main()
