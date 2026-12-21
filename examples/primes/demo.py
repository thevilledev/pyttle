import sys
import time
from concurrent.futures import ThreadPoolExecutor

import primes

STOP = 2_000_000 if "--time" in sys.argv else 100_000
PARTS = [(i * STOP // 4, (i + 1) * STOP // 4) for i in range(4)]


def in_four_python_threads(function):
    with ThreadPoolExecutor(4) as pool:
        return sum(pool.map(lambda part: function(*part), PARTS))


runs = {
    "one call": lambda: primes.count(0, STOP),
    "4 Python threads, GIL held": lambda: in_four_python_threads(primes.count_holding),
    "4 Python threads, GIL released": lambda: in_four_python_threads(primes.count),
    "4 native threads": lambda: primes.count_parallel(STOP, workers=4),
}
for name, run in runs.items():
    started = time.perf_counter()
    found = run()
    seconds = time.perf_counter() - started
    print(f"{name}: {found} primes" + (f" in {seconds:.2f} s" if "--time" in sys.argv else ""))
