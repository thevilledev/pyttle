"""Threads: allow_threads from 8 threads, re-entry from other threads while one is inside,
Rattle threads working inside allow_threads, Ctrl-C through check_signals, a daemon thread inside allow_threads
at interpreter exit, and allow_threads from a __del__ that runs during finalization."""

import array
import os
import signal
import subprocess
import sys
import textwrap
import threading
import time

import pytest

import pydemo

VALUES = array.array("d", range(500_000))
TOTAL = float(sum(range(500_000)))


def run_threads(count, target):
    results, errors = [None] * count, []

    def work(index):
        try:
            results[index] = target(index)
        except BaseException as error:  # reported below
            errors.append(error)

    threads = [threading.Thread(target=work, args=(index,)) for index in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not errors, errors
    return results


def test_allow_threads_from_eight_threads():
    assert run_threads(8, lambda index: [pydemo.sum_released(VALUES) for _ in range(20)]) == [[TOTAL] * 20] * 8
    assert run_threads(8, lambda index: pydemo.mean(VALUES)) == [TOTAL / len(VALUES)] * 8


def test_released_threads_run_concurrently():
    start = time.monotonic()
    assert run_threads(8, lambda index: pydemo.sleep_released(300)) == [300] * 8
    assert time.monotonic() - start < 8 * 0.3 * 0.75  # serialised sleeps would take 2.4 s


def test_reentry_while_another_thread_is_inside():
    inside = threading.Event()

    def long_call():
        inside.set()
        return pydemo.sleep_released(400)

    worker = threading.Thread(target=long_call)
    worker.start()
    assert inside.wait(5)
    time.sleep(0.05)
    assert worker.is_alive()
    # the extension is entered from this thread while the worker sits in allow_threads
    assert pydemo.add(1, 2) == 3 and pydemo.sum_released(VALUES) == TOTAL
    assert pydemo.busy_released(1000) == pydemo.busy_released(1000)
    worker.join(10)
    results = run_threads(4, lambda index: pydemo.call_after(50, lambda: pydemo.add(index, 1)))
    assert results == [1, 2, 3, 4]


def test_busy_work_released_lets_python_threads_progress():
    ticks = []
    stop = threading.Event()

    def ticker():
        while not stop.is_set():
            ticks.append(1)
            time.sleep(0.001)

    thread = threading.Thread(target=ticker)
    thread.start()
    try:
        pydemo.busy_released(200_000_000)
    finally:
        stop.set()
        thread.join(5)
    assert len(ticks) > 5


def test_rattle_threads_inside_allow_threads():
    for workers in (1, 2, 7, 64):
        assert pydemo.parallel_sum(VALUES, workers) == pytest.approx(TOTAL)
    assert pydemo.parallel_sum(array.array("d"), 4) == 0.0
    with pytest.raises(ValueError):
        pydemo.parallel_sum(VALUES, 0)
    assert run_threads(8, lambda index: pydemo.parallel_sum(VALUES, 4)) == [pytest.approx(TOTAL)] * 8


@pytest.mark.skipif(threading.current_thread() is not threading.main_thread(), reason="signals need the main thread")
def test_ctrl_c_through_check_signals():
    # A Python thread cannot raise the signal (spin_checked keeps the GIL): another process sends SIGINT, as a
    # terminal's Ctrl-C would.
    killer = subprocess.Popen(["sh", "-c", "sleep 0.3; kill -INT %d" % os.getpid()])
    start = time.monotonic()
    try:
        with pytest.raises(KeyboardInterrupt):
            pydemo.spin_checked(20_000)
    finally:
        killer.wait(30)
    assert time.monotonic() - start < 10


@pytest.mark.skipif(not hasattr(signal, "alarm"), reason="no SIGALRM")
def test_alarm_handler_exception_through_check_signals():
    class Alarm(Exception):
        pass

    def handler(signum, frame):
        raise Alarm()

    previous = signal.signal(signal.SIGALRM, handler)
    try:
        signal.alarm(1)
        with pytest.raises(Alarm):
            pydemo.spin_checked(20_000)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    assert pydemo.spin_checked(10) is False  # no signal: runs out its time


def run_script(source, timeout=20):
    env = dict(os.environ)
    folder = os.path.dirname(pydemo.__file__)
    env["PYTHONPATH"] = os.pathsep.join([folder] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    return subprocess.run([sys.executable, "-c", textwrap.dedent(source)], env=env, capture_output=True,
                          text=True, timeout=timeout)


def test_daemon_thread_inside_allow_threads_at_exit():
    for _ in range(3):
        result = run_script("""
            import threading, time, pydemo
            started = threading.Event()
            def loop():
                started.set()
                while True:
                    pydemo.sleep_released(20)
                    pydemo.busy_released(100_000)
            for _ in range(3):
                threading.Thread(target=loop, daemon=True).start()
            started.wait(5)
            time.sleep(0.1)
            print("exiting")
        """)
        assert result.returncode == 0, (result.returncode, result.stderr)
        assert result.stdout.strip() == "exiting"


def test_daemon_threads_that_wait_for_the_gil_at_exit():
    """The interpreter begins to finalize while they are on their way out of allow_threads. Before 3.14 it ends such threads
    with pthread_exit, which must not get as far as native frames."""
    for _ in range(5):
        result = run_script("""
            import atexit, threading, time, pydemo
            class Late:
                def __del__(self, nap=time.sleep):
                    nap(0.05)  # lets go of the GIL, so that the threads get it, and with it their end
            late = Late()
            late.me = late
            def loop():
                while True:
                    pydemo.hammer(pair, 100)
                    pydemo.busy_released(5000)
            pair = pydemo.Pair()
            for _ in range(8):
                threading.Thread(target=loop, daemon=True).start()
            atexit.register(pydemo.spin_checked, 20)  # all of them wait when the shutdown begins
            time.sleep(0.05)
        """)
        assert (result.returncode, result.stderr) == (0, "")


def test_allow_threads_from_del_during_finalization():
    """Must print 4.5, then `del: 4.5`, and exit 0. A shim that parked every thread while the interpreter finalizes
    would hang here: the finalizing thread itself must get the GIL back."""
    result = run_script("""
        import array, sys
        import pydemo
        values = array.array("d", range(10))
        class Late:
            def __del__(self):
                sys.stderr.write("del: %r\\n" % pydemo.mean(values))
                sys.stderr.write("released: %r\\n" % pydemo.sum_released(values))
        late = Late()
        late.me = late  # a cycle, collected only while the interpreter finalizes
        print(pydemo.mean(values))
    """)
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert result.stdout.strip() == "4.5"
    assert "del: 4.5" in result.stderr and "released: 45.0" in result.stderr
