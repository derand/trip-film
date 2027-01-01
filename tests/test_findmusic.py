"""Searching for music, without the network: answers as the catalogues give them."""
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from test_prep import clip, jpg, tf
from tflib import findmusic
from tflib.project import Project, TfError, read_tsv

BY, SA = "https://creativecommons.org/licenses/by/3.0/", "https://creativecommons.org/licenses/by-sa/3.0/"


def ov(title, seconds=100, url=BY, **more):
    return {"title": title, "creator": "Ann", "duration": seconds * 1000, "license_url": url, "genres": ["folk"], "tags": [{"name": "guitar"}],
            "source": "jamendo", "foreign_landing_url": "https://a.example/1", "url": "https://a.example/f"} | more


class Search(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(tmp.name).resolve()
        jpg(base / "media/a.jpg", (800, 600), "2021:06:01 10:00:00")
        tf("init", base / "media", base / "film")
        self.pr, self.asked = Project.open(str(base / "film")), []
        clip(base / "song.m4a", 5)
        self.song = (base / "song.m4a").read_bytes()
        findmusic._pieces.clear()
        self.answers = {
            "openverse": {"results": [ov("Good\tone\n"), ov("Short", 20), ov("Drum SamplePack"), ov("Alike", url=SA), ov("Sung", tags=[{"name": "vocal"}]),
                                      ov("Loop", tags=[{"name": "loops"}]), ov("Plain", url=BY, **{}) | {"url": "http://a.example/f"}]},
            "ccmixter": [{"upload_name": "Mix", "user_name": "bo", "license_url": BY, "upload_tags": ",sample,chill,loops,", "upload_extra": {"bpm": 90},
                          "file_page_url": "https://c.example", "files": [{"download_url": "https://c.example/m.mp3", "file_format_info":
                                                                          {"media-type": "audio", "default-ext": "mp3", "ps": "2:28"}}]}],
            "incompetech": [{"title": "Piece", "instruments": "Guitar, Drums", "feel": "Calm", "length": "00:03:35", "bpm": "72", "filename": "A b.mp3",
                             "license": BY, "isrc": "X"}, {"title": "Other", "instruments": "Tuba", "length": "00:03:00", "license": BY}]}

    def fetch(self, url, most_mb=20, page=""):
        self.asked.append(url)
        for k, v in self.answers.items():
            if k in url:
                if isinstance(v, Exception):
                    raise v
                return json.dumps(v, ensure_ascii=False).encode() if k != "ccmixter" else json.dumps(v).encode().replace(b"Mix", b"Mix\x0b\xe9")
        return self.song

    def run_(self, *a):
        with mock.patch.object(findmusic, "fetch", self.fetch), mock.patch.object(findmusic.time, "sleep"):
            return findmusic.run(self.pr, *a)

    def test_asks_first(self):
        self.assertIn("'guitar', 'calm piano'", self.run_("guitar, calm piano", "", False))
        self.assertEqual(self.asked, [])

    def test_only_what_a_film_may_use(self):
        said = self.run_("guitar", "", True)
        rows = read_tsv(self.pr.root / "music/found.tsv")
        self.assertEqual({r["title"] for r in rows}, {"Good one", "Sung", "Mix \ufffd", "Piece"})
        self.assertIn("SINGING", next(r["about"] for r in rows if r["title"] == "Sung"))
        self.assertIn("2:28  bo – Mix \ufffd  [CC BY 3.0, ccmixter, 90 beats", said)

    def test_one_site_is_down(self):
        self.answers["ccmixter"] = TfError("ccmixter.org answered 503")
        self.answers["openverse"] = {"strange": 1}
        said = self.run_("guitar", "", True)
        self.assertIn("Piece", said)
        self.assertIn("answered 503", said)
        self.assertIn("not understood", said)
        self.answers["incompetech"] = TfError("down")
        findmusic._pieces.clear()
        with self.assertRaises(TfError):
            self.run_("guitar", "", True)

    def test_download(self):
        self.run_("guitar", "", True)
        nr = next(r["nr"] for r in read_tsv(self.pr.root / "music/found.tsv") if r["title"] == "Good one")
        before = len(self.asked)
        self.assertIn("would be downloaded", self.run_("", nr, False))
        self.assertEqual(len(self.asked), before)
        self.assertIn("Ann – Good one, CC BY 3.0", self.run_("", nr, True))
        self.assertTrue((self.pr.root / "music/Ann - Good one.m4a").is_file())
        self.song = b"<html>please log in</html>"
        with self.assertRaisesRegex(TfError, "did not send music"):
            self.run_("", nr, True)
        with self.assertRaisesRegex(TfError, "no number"):
            self.run_("", "99", True)
        self.assertEqual({p.name for p in (self.pr.root / "music").iterdir()}, {"found.tsv", "Ann - Good one.m4a"})

    def test_addresses(self):
        with self.assertRaises(TfError):
            findmusic.fetch("file:///etc/passwd")
        self.assertEqual(findmusic.licence("http://creativecommons.org/licenses/by-nc/3.0/"), "")
        self.assertEqual(findmusic.licence("https://creativecommons.org/publicdomain/zero/1.0/"), "CC0")


if __name__ == "__main__":
    unittest.main()
