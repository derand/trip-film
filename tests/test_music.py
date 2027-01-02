"""Fitting music: length, beat across the cuts, loudness, the plan and its mistakes. The tracks are made here."""
import pathlib
import subprocess
import tempfile
import unittest

import numpy as np

from test_prep import jpg, tf
from tflib import edl, ff, maps, music
from tflib.project import Project, TfError

SR, BEAT = 48000, 0.6  # 100 beats a minute
CHORDS = [(220, 277, 330), (196, 247, 294), (175, 220, 262), (165, 208, 247)]
HEAD = "\t".join(edl.COLS)


def track(path: pathlib.Path, bars: int, level: float = 0.3, silence: float = 0.0) -> None:
    """A click on every beat and a chord for every bar, four chords in turn."""
    t = np.arange(int(4 * BEAT * SR)) / SR
    click = np.exp(-(t % BEAT) * 90) * np.sin(2 * np.pi * 1500 * t)
    x = np.concatenate([sum(np.sin(2 * np.pi * f * t) for f in CHORDS[k % 4]) * 0.12 + click for k in range(bars)]) * level
    x = np.concatenate([np.zeros(int(silence * SR)), x])
    subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-ac", "2", str(path)],
                   input=x.astype("<f4").tobytes(), check=True)


def clicks(x: np.ndarray) -> np.ndarray:
    """Times of the clicks."""
    y = np.abs(np.diff(x[:, 0], prepend=0))
    n = SR // 200
    e = y[:len(y) // n * n].reshape(-1, n).max(1)
    hit = np.where(e > 0.4 * np.quantile(e, 0.99))[0]
    return hit[np.r_[True, np.diff(hit) > 20]] * n / SR


class Fitting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = pathlib.Path(cls.tmp.name) / "song.wav"
        track(cls.path, 34, silence=3)  # 82 s of music after 3 s of nothing
        cls.a = music.analyse(cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def fit(self, target, start="", seam=1):
        x, at, did = music.fit(self.path, self.a, start, target, seam)
        self.assertEqual(len(x), round(target * SR))
        return x, at, did

    def even(self, x):
        gaps = np.diff(clicks(x))
        self.assertGreater(len(gaps), 20)
        self.assertLess(np.abs(gaps - BEAT).max(), 0.012)  # also at the cuts

    def test_analysis(self):
        self.assertAlmostEqual(60 / self.a["period"], 100, delta=0.5)
        self.assertAlmostEqual(self.a["from"], 3, delta=0.15)

    def test_shorter(self):
        x, at, did = self.fit(50)
        self.assertEqual(len(at), 1)
        self.assertIn("left out", did)
        self.even(x)
        self.assertNotAlmostEqual(at[0], self.fit(50, seam=2)[1][0], delta=1)

    def test_longer(self):
        for target in (100, 250):  # one repeat is enough for the first only
            x, at, did = self.fit(target)
            self.assertIn("repeated", did)
            self.even(x)
            self.assertLess(target - clicks(x)[-1], 3)
        self.assertGreater(len(at), 1)

    def test_last_part(self):
        x, at, did = self.fit(30, start="end")
        self.assertEqual((at, did), ([], "whole"))
        self.even(x)
        self.assertGreater(clicks(x)[-1], 27)

    def test_harmony_goes_on(self):
        for target in (82 - 9 * 2.4, 82 + 9 * 2.4):  # 9 bars to lose or to win, but the chords come back every 4
            x, at, did = self.fit(target)
            self.assertIn("into the track", did)
            self.even(x)
            lead = clicks(x)[0]
            roots = []
            for k in range(int((target - lead) / (4 * BEAT)) - 1):
                part = x[int((lead + k * 4 * BEAT + 0.3) * SR):][:SR, 0]
                heard = np.abs(np.fft.rfft(part * np.hanning(SR)))
                roots.append(int(np.argmax([heard[list(c)].sum() for c in CHORDS])))
            self.assertEqual({(b - a) % 4 for a, b in zip(roots, roots[1:])}, {1}, roots)

    def test_weak_join(self):
        self.assertNotIn("WEAK", self.fit(82 + 8 * 2.4)[2])
        p = self.path.with_name("other.wav")
        x = music.pcm(self.path, SR, 2)
        t = np.arange(len(x)) / SR
        rising = np.sin(2 * np.pi * (200 * t + 6 * t ** 2))[:, None] * 0.3 * (0.2 + t / t[-1])[:, None]  # never the same again
        subprocess.run([ff.tool("ffmpeg"), "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-", str(p)],
                       input=(x * 0.5 + rising).astype("<f4").tobytes(), check=True)
        _, at, did = music.fit(p, music.analyse(p), "", 60, 1)
        self.assertIn("WEAK JOIN", did)
        self.assertIn("without any cut", did.lower())

    def test_no_beat(self):
        p = self.path.with_name("tone.wav")
        ff.ffmpeg("-f", "lavfi", "-i", "sine=f=300:r=48000:d=6", str(p))
        x, _, _ = music.fit(p, music.analyse(p), "", 25, 1)
        self.assertEqual(len(x), 25 * SR)
        self.assertGreater(np.sqrt((x[:20 * SR].reshape(-1, SR // 2, 2) ** 2).mean((1, 2))).min(), 0.02)  # no hole
        self.assertLess(np.abs(x[-100:]).max(), 0.01)


class Plan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(cls.tmp.name).resolve()
        cls.root = base / "film"
        for k in range(4):
            jpg(base / f"media/{k}.jpg", (800, 600), f"2021:06:01 10:0{k}:00", color=(60 * k, 90, 90))
        tf("init", base / "media", cls.root)
        tf("prep", cls.root)
        (cls.root / "edl.tsv").write_text(HEAD + "\n" + "".join(
            f"{k}.jpg\t0\t16\t{'Hills' if k == 2 else ''}\t\t\t{'black' if k == 2 else ''}\t\t\n" for k in range(4)), encoding="utf-8")
        (cls.root / "music").mkdir()
        cls.empty = tf("music", cls.root)
        track(cls.root / "music/loud.wav", 25, 0.5)
        track(cls.root / "music/soft.wav", 25, 0.05)
        cls.listed = tf("music", cls.root)
        cls.plan("\tloud.wav\t\t\tSong A, CC BY", "Hills\tsoft.wav\t\t\tSong B, CC BY")
        cls.said = tf("music", cls.root)
        cls.made = tf("render", cls.root, "--size", "320x180")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def plan(cls, *rows):
        (cls.root / "music.tsv").write_text("\n".join(["\t".join(music.COLS), *rows]) + "\n", encoding="utf-8")

    def test_words(self):
        self.assertIn("There is no music yet", self.empty)
        self.assertIn("loud.wav: 1:00.0, 100 beats", self.listed)
        self.assertIn("Hills", self.listed)
        self.assertIn("0:30.2", self.said)  # the middle of the black: 16 + 15 - 1.6 / 2
        self.assertIn("Song A, CC BY\nSong B, CC BY", self.said)
        self.assertIn("soft.wav", self.made)

    def test_same_loudness(self):
        x = music.pcm(self.root / "drafts/draft-01.mp4", SR, 2)
        a, b = (20 * np.log10(np.sqrt((x[s * SR:(s + 10) * SR] ** 2).mean())) for s in (10, 40))
        self.assertAlmostEqual(a, b, delta=1)
        self.even_at_change(x)

    def even_at_change(self, x):
        level = np.sqrt((x[int(26 * SR):int(34 * SR)].reshape(-1, SR // 2, 2) ** 2).mean((1, 2)))
        self.assertLess((level < 0.1 * np.median(level)).sum(), 6)  # half seconds

    def test_mistakes(self):
        rows = edl.load(Project.open(str(self.root)))[0]
        try:
            for bad, why in ((["\tnone.wav"], "no music file"), (["Sea\tloud.wav"], "no chapter 'Sea'"), (["Hills\tloud.wav"], "start of the film"),
                             (["\tloud.wav\tsoon"], "start is a number"), (["\tloud.wav", "\tsoft.wav"], "later in the film")):
                self.plan(*bad)
                with self.assertRaisesRegex(TfError, why):
                    music.plan(Project.open(str(self.root)), rows)
        finally:
            self.plan("\tloud.wav\t\t\tSong A, CC BY", "Hills\tsoft.wav\t\t\tSong B, CC BY")

    def test_credits_on_the_picture(self):
        (self.root / "stats.tsv").write_text("7\tdays\ncredit\tSong A, CC BY\n", encoding="utf-8")
        self.assertEqual(maps.numbers(Project.open(str(self.root))),
                         [("7", "days"), ("credit", "Song A, CC BY"), ("credit", "Song B, CC BY")])


if __name__ == "__main__":
    unittest.main()
