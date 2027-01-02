"""Finding voices, wind and loud moments in made-up sounds."""
import pathlib
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_prep import clip, tf  # noqa: E402  (sets the path to the skill too)
from tflib import edl, hear  # noqa: E402
from tflib.project import Project, read_tsv, write_tsv  # noqa: E402

SR = 16000
RNG = np.random.default_rng(1)


def voice(seconds: float) -> np.ndarray:
    """Overtones of a pitch that glides, in syllables."""
    t = np.arange(int(seconds * SR)) / SR
    turn = 2 * np.pi * np.cumsum(140 + 30 * np.sin(2 * np.pi * 1.3 * t)) / SR
    return sum(np.sin(k * turn) / k ** 0.7 for k in range(1, 16)) * (0.3 + 0.7 * np.abs(np.sin(2 * np.pi * 2 * t))) * 0.06


def noise(seconds: float, top: float) -> np.ndarray:
    n = int(seconds * SR)
    f = np.fft.rfft(RNG.standard_normal(n))
    f[np.fft.rfftfreq(n, 1 / SR) > top] = 0
    x = np.fft.irfft(f, n)
    return x / x.std()


def write(path: pathlib.Path, x: np.ndarray) -> pathlib.Path:
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, SR, 0, "NONE", ""))
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return path


class Hear(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = pathlib.Path(t.name).resolve()

    def found(self, x, what):
        return [(a, z) for a, z, w in hear.spans(write(self.dir / "a.wav", x)) if w == what]

    def test_voice_in_surf(self):
        x = noise(20, 6000) * 0.01
        x[5 * SR:8 * SR] += voice(3)
        (a, z), = [s for s in self.found(x, "voice") if s[1] - s[0] > 1]
        self.assertAlmostEqual(a, 5, delta=0.5)
        self.assertAlmostEqual(z, 8, delta=0.5)

    def test_no_voice(self):
        # now and then noise looks like a voice for a moment, more than that would make the hint useless
        self.assertLess(sum(z - a for a, z in self.found(noise(120, 6000) * 0.05, "voice")), 1.5)
        self.assertEqual(self.found(noise(20, 120) * 0.1, "voice"), [])
        self.assertEqual(self.found(np.zeros(5 * SR), "voice"), [])
        self.assertEqual(hear.spans(write(self.dir / "b.wav", np.zeros(300))), [])

    def test_one_short_word(self):
        x = noise(20, 6000) * 0.01
        x[int(9 * SR):int(9.2 * SR)] += voice(1)[int(0.1 * SR):int(0.3 * SR)]
        self.assertTrue(any(8.8 < a < 9.2 and z < 9.5 for a, z in self.found(x, "voice")))

    def test_wind_and_bang(self):
        x = noise(20, 6000) * 0.005
        x[4 * SR:10 * SR] += noise(6, 100) * 0.1
        (a, z), = self.found(x, "wind")
        self.assertTrue(3.5 < a < 4.6 and 9.4 < z < 10.5, (a, z))
        x = noise(20, 6000) * 0.02
        x[15 * SR:int(15.4 * SR)] *= 20
        (a, z), = self.found(x, "loud")
        self.assertTrue(14.8 < a < 15.1 and 15.3 < z < 15.6, (a, z))

    def test_remarks(self):
        clip(self.dir / "m/v.mp4", 6)
        root = self.dir / "p"
        tf("init", self.dir / "m", root)
        tf("prep", root)
        pr = Project.open(str(root))
        self.assertTrue(pr.sound.is_file())
        write_tsv(pr.sound, ["file", "start", "end", "what"], [{"file": "v.mp4", "start": 2, "end": 3, "what": "voice"},
                                                              {"file": "v.mp4", "start": 4.5, "end": 5, "what": "loud"}])
        for start, end, level, says in ((0, 2.5, 0.8, ["ends inside"]), (2.5, 4.2, 0.8, ["starts inside"]), (1, 4, 0.8, []),
                                        (0, 2.5, "", []), (0, 1.5, 0.8, ["one more voice"]), (0, 3.7, 0.8, []), (3.5, 6, 0.8, ["something loud"])):
            (root / "edl.tsv").write_text("\t".join(edl.COLS) + f"\nv.mp4\t{start}\t{end}\t\t\t{level}\t\t\t\n", encoding="utf-8")
            said = [r for r in edl.load(pr)[2] if "voice" in r or "loud" in r]
            self.assertEqual([s in r for s, r in zip(says, said)], [True] * len(said), (start, end, said))
            self.assertEqual(len(said), len(says))
        for end, change, warns in ((3.5, "", True), (4.2, "", True), (4.7, "", False), (4.2, "fade:0.4", False)):  # the cross-fade takes 1 s of the clip
            (root / "edl.tsv").write_text("\t".join(edl.COLS) + f"\nv.mp4\t1\t{end}\t\t\t0.3\nv.mp4\t1\t{end}\t\t\t0.8\n"
                                          f"v.mp4\t0\t4\t\t\t\t{change}\t\t\n", encoding="utf-8")
            said = [r for r in edl.load(pr)[2] if "too soon after a voice (2-3 s)" in r]
            self.assertEqual(len(said), warns, (end, change, said))
            self.assertTrue(all(r.startswith("row 2") for r in said))


if __name__ == "__main__":
    unittest.main()
