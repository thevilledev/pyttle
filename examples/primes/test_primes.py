import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import primes


def test_all_three_agree():
    assert primes.count(0, 1000) == primes.count_holding(0, 1000) == primes.count_parallel(1000) == 168
    assert primes.count(10, 20) == 4
    assert primes.count(5, 5) == primes.count(9, 3) == primes.count_parallel(0) == 0
    assert primes.count_parallel(1000, workers=7) == primes.count_parallel(3, workers=64) + 167 == 168


def test_arguments():
    with pytest.raises(OverflowError):
        primes.count(-1, 5)
    for workers in (0, 65):
        with pytest.raises(ValueError, match="workers must be 1 to 64"):
            primes.count_parallel(10, workers=workers)


def test_many_python_threads_at_once():
    with ThreadPoolExecutor(8) as pool:
        assert list(pool.map(lambda _: primes.count(0, 20000), range(16))) == [2262] * 16


def progress_of_this_thread(function):
    """How often this thread gets to run while another one is inside `function`."""
    inside, done = threading.Event(), threading.Event()

    def call():
        inside.set()
        function(0, 1_000_000)
        done.set()

    worker = threading.Thread(target=call)
    worker.start()
    inside.wait()
    steps = 0
    while not done.is_set():
        steps += 1
        time.sleep(0.001)
    worker.join()
    return steps


def test_the_gil_is_released():
    """With the GIL held this thread is stopped during the whole call, so it takes a step or two around it. Where there is
    no GIL to hold, no call stops anybody."""
    assert progress_of_this_thread(primes.count) > 10
    if getattr(sys, "_is_gil_enabled", lambda: True)():
        assert progress_of_this_thread(primes.count_holding) < 10
    else:
        assert progress_of_this_thread(primes.count_holding) > 10


def test_ctrl_c_stops_the_call_that_checks_signals():
    signal.setitimer(signal.ITIMER_REAL, 0.1)
    previous = signal.signal(signal.SIGALRM, lambda *_: signal.raise_signal(signal.SIGINT))
    try:
        with pytest.raises(KeyboardInterrupt):
            primes.count_holding(0, 2**63)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
