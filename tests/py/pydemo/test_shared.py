"""What makes a class fit for threads, on any build: `PyShared` (owned references in the value of a class, dropped by
attached and detached threads), a class whose value is behind a lock, and the copies of bytearrays."""

import threading
import time
import weakref

import pytest

import pydemo
from pydemo import Pair, Relay


class Marker:
    def __call__(self, argument):
        return argument


def test_flavor_of_the_file():
    assert pydemo.flavor() in ("abi3", "abi3t") and pydemo.__file__.endswith(pydemo.flavor() + ".so")


def test_a_value_holds_python_objects():
    marker, before = Marker(), pydemo.alive()
    relay = Relay(marker)
    assert relay.target is marker and relay.last is None
    result = Marker()
    assert relay(result) is result and relay.last is result
    assert relay("text") == "text" and relay.last == "text"
    watch, gone = weakref.ref(marker), weakref.ref(result)
    del result
    assert gone() is None  # the relay let go of it at the next call
    del marker
    assert watch() is not None
    del relay
    assert watch() is None and pydemo.alive() == before


def test_errors_pass_through():
    def fail(argument):
        raise KeyError(argument)

    relay = Relay(fail)
    with pytest.raises(KeyError):
        relay(1)
    assert relay.last is None
    with pytest.raises(TypeError):
        Relay(5)(1)


def test_a_call_may_come_back():
    relay = Relay(lambda depth: relay(depth - 1) if depth else "bottom")
    assert relay(20) == "bottom" and relay.last == "bottom"


def test_references_dropped_without_the_interpreter():
    markers = [Marker() for _ in range(9)]
    watches = [weakref.ref(marker) for marker in markers]
    assert pydemo.drop_detached(markers) == 9
    assert all(watch() is not None for watch in watches)
    markers.clear()
    # drop_detached took the interpreter back at its end, and released them then
    assert [watch() for watch in watches] == [None] * 9
    assert pydemo.drop_detached([]) == 0


def test_references_that_a_thread_leaves_behind():
    watches = []

    def work():
        for count in range(1, 101):
            marker = Marker()
            watches.append(weakref.ref(marker))
            assert pydemo.keep_for_this_thread(marker) == count

    for _ in range(5):
        thread = threading.Thread(target=work)
        thread.start()
        thread.join()
    assert len(watches) == 500
    # Dropped references wait for the end of an allow_threads. Before 3.13, `join` returns a moment before the thread has
    # really ended.
    deadline = time.monotonic() + 10
    while any(watch() is not None for watch in watches) and time.monotonic() < deadline:
        pydemo.drop_detached([])
        time.sleep(0.01)
    assert [watch() for watch in watches] == [None] * 500


def test_pair():
    pair = Pair()
    pair.bump()
    assert pair.values == (1, 1) and pair.torn() is False
    assert pydemo.hammer(pair, 100) == (100, 0) and pydemo.hammer(pair, 100, read=True) == (100, 0)
    assert pair.values == (101, 101)


def test_bytearray_copies():
    data = bytearray(b"aaaa")
    assert pydemo.bytes_agree(data) == (4, True) and pydemo.bytes_agree(bytearray()) == (0, True)
    pydemo.bytearray_write(data, 1, b"bc")
    assert data == b"abca" and pydemo.bytes_agree(data) == (4, False)
    pydemo.bytearray_write(data, 4, b"")
    for at, text in ((3, b"xx"), (5, b""), (2**64 - 1, b"xx")):
        with pytest.raises(IndexError):
            pydemo.bytearray_write(data, at, text)
    assert data == b"abca"


def test_copies_of_arrays():
    import array

    assert pydemo.copies_keep_still(array.array("d", [1.0, 2.0, 4.0])) == (7.0, True)
    assert pydemo.copies_keep_still(array.array("d")) == (0.0, True)


def test_cell_and_containers():
    assert pydemo.churn_cell(100) == 0
    table = {index: str(index) for index in range(50)}
    assert pydemo.matching_items(table) == (50, 0) and pydemo.matching_gets(table, 60) == (50, 0)
    assert pydemo.text_length(["a", "bc"]) == 3
