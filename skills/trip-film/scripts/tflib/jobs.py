"""Run many small jobs at once without taking the whole computer."""
import contextlib
import fcntl
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import ff
from .project import Project, TfError

CORES = max(1, (os.cpu_count() or 2) // 2)  # the other half stays with the user


def running(pr: Project) -> str:
    """The long command that works in this project right now, with the time it began; empty: none."""
    try:
        with open(pr.root / ".busy", encoding="utf-8") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return f.read().strip() or "another command"
    except OSError:  # never used, or a disk that knows no locks
        pass
    return ""


@contextlib.contextmanager
def alone(pr: Project, what: str):
    """Two runs at once would spoil each other's files. The lock goes away with its process, also when that is killed."""
    with open(pr.root / ".busy", "a", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TfError(f"still at work in this project: {running(pr) or 'another command'}. Nothing is stuck: "
                          "wait until it ends, its output shows how far it is") from None
        except OSError:
            pass
        f.truncate(0)
        f.write(f"{what}, since {time.strftime('%H:%M')}\n")
        f.flush()
        yield


def tick(n: int, of: int) -> None:
    """A sign of life from a slow step."""
    if n % max(1, of // 10) == 0 or n == of:
        print(f"  {n}/{of}", flush=True)


def left_text(seconds: float, done: int, of: int, after: float = 0.0) -> str:
    """The time still needed, once there is enough to work it out from; after: later steps, in times of this one."""
    if seconds < 20 or done < 3 or (done == of and not after):
        return ""
    return f", roughly {max(1, round((seconds / done * of * (1 + after) - seconds) / 60))} min left"


def each(name: str, todo: list, workers: int, fn, after: float = 0.0) -> dict[int, str]:
    """fn(item) for every item; returns {index: error}. Jobs stopped for lack of memory are repeated one at a time."""
    if not todo:
        return {}
    print(f"{name}: {len(todo)}", flush=True)
    t0, bad, again = time.time(), {}, []
    with ThreadPoolExecutor(max(1, workers)) as ex:
        left = {ex.submit(fn, x): i for i, x in enumerate(todo)}
        try:
            for n, f in enumerate(as_completed(left), 1):
                e = f.exception()
                if isinstance(e, ff.Killed) and workers > 1:
                    again.append(left[f])
                elif e:
                    bad[left[f]] = str(e).strip().split("\n")[-1][:300] or type(e).__name__
                if n % max(1, len(todo) // 10) == 0 or n == len(todo):
                    print(f"  {n}/{len(todo)}, {(t := time.time() - t0):.0f} s{left_text(t, n, len(todo), after)}", flush=True)
        except KeyboardInterrupt:
            ex.shutdown(cancel_futures=True)
            raise
    if again:
        for j, e in each(name + ", again one at a time", [todo[i] for i in again], 1, fn).items():
            bad[again[j]] = e
    return bad
