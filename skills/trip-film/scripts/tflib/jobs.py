"""Run many small jobs at once without taking the whole computer."""
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import ff

CORES = max(1, (os.cpu_count() or 2) // 2)  # the other half stays with the user


def each(name: str, todo: list, workers: int, fn) -> dict[int, str]:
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
                    print(f"  {n}/{len(todo)}, {time.time() - t0:.0f} s", flush=True)
        except KeyboardInterrupt:
            ex.shutdown(cancel_futures=True)
            raise
    if again:
        for j, e in each(name + ", again one at a time", [todo[i] for i in again], 1, fn).items():
            bad[again[j]] = e
    return bad
