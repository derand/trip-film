"""Find long, calm stretches in videos: no sharp turns, no hand-held jerks.

Frames are decoded at 5 fps, 192x108 grey; the shift between neighbours comes from phase correlation. A drone yaw or
a fast pan is a large shift, a jerk is a sudden change of the shift. Forward flight barely moves the centre of the
frame, so it counts as calm.
"""
import pathlib
import subprocess

import numpy as np

from . import ff

FPS, W, H = 5, 192, 108
MAX_SPEED, MAX_JERK = 12.0, 6.0  # % of the frame width per second, and its change
WIN = np.outer(np.hanning(H), np.hanning(W)).astype(np.float32)


def shifts(path: pathlib.Path) -> np.ndarray:
    cmd = [ff.tool("ffmpeg"), "-v", "error", "-threads", "2", "-i", str(path), "-vf",
           f"fps={FPS},scale={W}:{H},format=gray", "-f", "rawvideo", "-"]
    out, prev = [], None
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL) as p:
        while len(b := p.stdout.read(W * H)) == W * H:
            cur = np.fft.rfft2(np.frombuffer(b, np.uint8).reshape(H, W).astype(np.float32) * WIN)
            if prev is not None:
                r = prev * np.conj(cur)
                c = np.fft.irfft2(r / (np.abs(r) + 1e-9), s=(H, W))
                y, x = np.unravel_index(np.argmax(c), c.shape)
                out.append((x - W if x > W // 2 else x, y - H if y > H // 2 else y, c[y, x]))
            prev = cur
        err = p.stderr.read()
    if p.returncode:
        raise RuntimeError(err.decode(errors="replace").strip()[-200:])
    return np.array(out, dtype=float).reshape(-1, 3)


def spans(path: pathlib.Path, min_len: float = 3.0) -> tuple[list[tuple[float, float, float]], str]:
    """Calm spans (start, end, mean speed), longest first, and one sign per second: . calm, o moving, X turn or cut."""
    m = shifts(path)
    if len(m) < 2 * FPS:  # under two seconds there is nothing to pick
        return [], ""
    v = m[:, :2] * FPS * 100.0 / W
    speed = np.hypot(v[:, 0], v[:, 1])
    jerk = np.r_[0.0, np.hypot(*np.diff(v, axis=0).T)]
    one = np.ones(FPS) / FPS  # smooth over a second, so one mismatched frame does not split a span
    sp, jk = np.convolve(speed, one, "same"), np.convolve(jerk, one, "same")
    bad = (sp > MAX_SPEED) | (jk > MAX_JERK) | (m[:, 2] < 0.03)
    res, start = [], None
    for i, b in enumerate(np.r_[bad, True]):
        if not b and start is None:
            start = i
        elif b and start is not None:
            if (i - start) / FPS >= min_len:
                res.append((start / FPS, i / FPS, float(sp[start:i].mean())))
            start = None
    strip = ""
    for s in range(0, len(sp), FPS):
        b = bad[s:s + FPS]
        strip += "X" if b.mean() > 0.5 and sp[s:s + FPS].max() > MAX_SPEED * 2 else "o" if b.any() else "."
    return sorted(res, key=lambda r: r[0] - r[1]), strip
