"""Stack calibration: mutual recursion Python <-> pydemo.apply up to the recursion limit ends in
RecursionError (not SIGTRAP, status 133); a deep repr from inside a callback; 64 threads each inside a nested
call; re-entrancy to depth 200; containers freed at once inside a callback. CPython 3.14 and later look at the stack
pointer for all of this, and the Rattle build brings its own stack. The deep cases also run in a subprocess, so that a stack overflow is reported
as a status instead of ending the test run."""

import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import textwrap
import threading
import weakref

import pytest

import pydemo


def recurse(depth):
    return pydemo.apply(recurse, depth + 1)


def test_mutual_recursion_reaches_recursion_error():
    with pytest.raises(RecursionError):
        recurse(0)
    assert pydemo.apply(lambda x: x + 1, 1) == 2  # the interpreter is usable afterwards


def test_mutual_recursion_with_a_higher_limit_in_a_subprocess():
    result = run_script("""
        import sys, pydemo
        sys.setrecursionlimit(5000)
        def recurse(depth):
            return pydemo.apply(recurse, depth + 1)
        try:
            recurse(0)
        except RecursionError:
            print("RecursionError")
    """)
    assert result.returncode == 0, (result.returncode, result.stderr[-2000:])
    assert result.stdout.strip() == "RecursionError"


@pytest.mark.skipif(sys.version_info < (3, 12), reason="3.11 has no check of its own")
def test_cpython_stops_the_chain_without_the_depth_guard():
    result = run_script("""
        import sys, pydemo
        sys.setrecursionlimit(1_000_000)
        pydemo._set_depth_limit(1_000_000)
        def recurse(depth):
            return pydemo.apply(recurse, depth + 1)
        try:
            recurse(0)
        except RecursionError:
            print("RecursionError")
    """)
    assert result.returncode == 0, (result.returncode, result.stderr[-2000:])
    assert result.stdout.strip() == "RecursionError"


def nested_list(depth):
    value = []
    for _ in range(depth):
        value = [value]
    return value


def test_deep_repr_from_a_callback():
    assert pydemo.apply(pydemo.repr_of, nested_list(200)) == "[" * 201 + "]" * 201
    try:
        text = pydemo.apply(pydemo.repr_of, nested_list(100_000))
    except RecursionError:
        pass  # CPython's C recursion guard
    else:
        assert text.startswith("[[[")


def test_deep_repr_in_a_subprocess():
    result = run_script("""
        import pydemo
        value = []
        for _ in range(200_000):
            value = [value]
        try:
            pydemo.apply(pydemo.repr_of, value)
            print("repr")
        except RecursionError:
            print("RecursionError")
    """)
    assert result.returncode == 0, (result.returncode, result.stderr[-2000:])
    assert result.stdout.strip() in ("repr", "RecursionError")


def nest(depth):
    return pydemo.nest(nest, depth)


def test_reentrancy_depth_200():
    assert nest(200) is None
    calls = []

    def counting(depth):
        calls.append(depth)
        return pydemo.nest(counting, depth)

    assert counting(200) is None and calls == list(range(200, -1, -1))


def test_64_threads_each_inside_a_nested_call():
    barrier = threading.Barrier(64, timeout=60)
    results, errors = [], []

    def bottom(depth):
        if depth == 0:
            barrier.wait()  # all 64 threads are inside 20 nested calls at once
            return pydemo.sleep_released(10)
        return pydemo.nest(bottom, depth)

    def work():
        try:
            results.append(pydemo.apply(lambda _: bottom(20), None))
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=work) for _ in range(64)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(120)
    assert not errors, errors[:3]
    assert len(results) == 64


class Cyclic:
    """Its instances are containers to CPython (Py_TPFLAGS_HAVE_GC), whose deallocation it may put off."""


def frees_at_once(_=None):
    item = Cyclic()
    watch = weakref.ref(item)
    del item
    return watch() is None


def limits_recursion(_=None):
    try:
        DEEP == TWIN
    except RecursionError:
        return True
    return False


DEEP, TWIN = nested_list(400_000), nested_list(400_000)  # comparing them needs more than 16 MiB of stack


def test_containers_are_freed_at_once_inside_a_callback():
    assert frees_at_once()
    assert pydemo.apply(frees_at_once, None)
    assert pydemo.nest(lambda _: pydemo.apply(frees_at_once, None), 1)
    assert frees_at_once()


def test_recursion_is_limited_inside_a_callback_and_after_it():
    assert limits_recursion()
    assert pydemo.apply(limits_recursion, None)
    assert limits_recursion()


def test_two_modules_in_turn(tmp_path):
    # A copy of the file is a module with a stack of its own (Rattle build), called from Python code that runs on the
    # stack of the first one.
    path = shutil.copy(pydemo.__file__, tmp_path)
    loader = importlib.machinery.ExtensionFileLoader("pydemo", path)
    other = importlib.util.module_from_spec(importlib.util.spec_from_loader("pydemo", loader))
    loader.exec_module(other)
    assert other.apply is not pydemo.apply and other.__file__ == str(path)
    seen = []

    def check(_=None):
        seen.append(frees_at_once() and limits_recursion())

    def outer(_):
        check()
        other.apply(middle, None)
        check()

    def middle(_):
        check()
        pydemo.apply(check, None)
        check()

    pydemo.apply(outer, None)
    check()
    thread = threading.Thread(target=pydemo.apply, args=(outer, None))
    thread.start()
    thread.join()
    assert seen == [True] * 11


def run_script(source, timeout=120):
    env = dict(os.environ)
    folder = os.path.dirname(pydemo.__file__)
    env["PYTHONPATH"] = os.pathsep.join([folder] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
    return subprocess.run([sys.executable, "-c", textwrap.dedent(source)], env=env, capture_output=True,
                          text=True, timeout=timeout)
