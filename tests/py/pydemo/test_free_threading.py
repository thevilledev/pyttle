"""Races: many threads in the extension at once. Each test runs for a while (PYTTLE_RACE_SECONDS, by default 1 s where the
GIL is off and 0.1 s where it is on, since these tests hold there too) and looks for what a race leaves behind: a torn
value, a lost count, two classes where there should be one, a wrong or freed object, a crash."""

import gc
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import sysconfig
import textwrap
import threading
import time
import weakref

import pytest

import pydemo
from pydemo import Countdown, Counter, Holder, Note, Pair, Point, Relay, Tag

FREE = not getattr(sys, "_is_gil_enabled", lambda: True)()
SECONDS = float(os.environ.get("PYTTLE_RACE_SECONDS") or (1.0 if FREE else 0.1))
THREADS = max(8, 2 * (os.cpu_count() or 4))


@pytest.mark.skipif(not sysconfig.get_config_var("Py_GIL_DISABLED"), reason="not a free-threaded build")
def test_the_gil_is_off():
    assert sys._is_gil_enabled() is False


def race(*workers, threads=THREADS, seconds=None):
    """Runs the workers, over and over, on `threads` threads that start together: worker(index, round). Returns how many
    rounds each thread made. The first exception is raised."""
    start, stop, errors, rounds = threading.Barrier(threads), threading.Event(), [], [0] * threads

    def work(index):
        worker = workers[index % len(workers)]
        try:
            start.wait(60)
            while not stop.is_set():
                worker(index, rounds[index])
                rounds[index] += 1
        except BaseException as error:
            errors.append(error)
            stop.set()

    running = [threading.Thread(target=work, args=(index,)) for index in range(threads)]
    for thread in running:
        thread.start()
    stop.wait(SECONDS if seconds is None else seconds)
    stop.set()
    for thread in running:
        thread.join(120)
    if errors:
        raise errors[0]
    assert not any(thread.is_alive() for thread in running)
    return rounds


def test_a_mutable_borrow_is_exclusive():
    pair = Pair()
    changed, seen, torn = [0] * THREADS, [0] * THREADS, [0] * THREADS

    def write(index, _):
        done, bad = pydemo.hammer(pair, 2000)
        changed[index] += done
        torn[index] += bad

    def read(index, _):
        done, bad = pydemo.hammer(pair, 2000, read=True)
        seen[index] += done
        torn[index] += bad

    race(write, read, write)
    assert sum(torn) == 0
    assert pair.values == (sum(changed), sum(changed))  # no change was lost
    assert sum(changed) > 0 and sum(seen) > 0
    pair.bump()  # nobody left the flag behind


def test_methods_of_one_mutable_object():
    counter, refused, added = Counter(), [0] * THREADS, [0] * THREADS

    def increment(index, _):
        try:
            counter.increment()
            added[index] += 1
        except RuntimeError as error:
            assert str(error) in ("already borrowed", "already mutably borrowed")
            refused[index] += 1

    def look(index, _):
        try:
            assert counter.peek() >= 0 and len(counter.history()) >= 0 and counter == counter
        except RuntimeError as error:
            assert "borrowed" in str(error)

    race(increment, look)
    assert counter.value == sum(added) == len(counter)
    assert counter.history() == list(range(sum(added)))


def test_methods_of_one_frozen_object():
    note, holder, relay = Note(1), Holder("a"), Relay(lambda it: it)

    def change(index, number):
        note.level = number
        holder.name = "ab"[number % 2] * 40
        relay(str(number))

    def look(index, _):
        assert note.level >= 0
        assert len(set(holder.name)) == 1
        assert relay.last is None or relay.last.isdigit()

    race(change, look)


def test_every_number_is_handed_out_once():
    countdown, taken = Countdown(200_000), [[] for _ in range(THREADS)]

    def take(index):
        taken[index].extend(countdown)  # its own __iter__ makes a copy: so count that way too
        while True:
            try:
                taken[index].append(-countdown.__next__())
            except StopIteration:
                return

    threads = [threading.Thread(target=take, args=(index,)) for index in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    shared = sorted(-number for numbers in taken for number in numbers if number < 0)
    assert shared == list(range(1, 200_001))


def test_attributes_of_one_object():
    """The instance dict is CPython's business, but it lives in pyttle's part of the object."""
    notes = [Note()]

    def change(index, number):
        note = notes[0]
        setattr(note, f"a{index % 4}", number)
        note.__dict__["b"] = number
        if number % 50 == 0:
            note.__dict__ = {"fresh": number}
        if number % 200 == 0:
            notes[0] = Note()

    def look(index, _):
        note = notes[0]
        watch = weakref.ref(note)
        assert watch() is note
        assert all(isinstance(value, int) for value in dict(note.__dict__).values())

    race(change, look)


def test_making_and_dropping_instances():
    before, shelf = pydemo.alive(), [None] * 64

    def churn(index, number):
        relay = Relay(Point(index, number))
        at = (index * 7 + number) % 64
        old, shelf[at] = shelf[at], relay if number % 2 else Pair()
        if type(old) is Relay:
            assert type(old.target) is Point
        assert repr(Point(1, 2) + Point(3, 4)) == "Point(4.0, 6.0)" and hash(Tag("t", index)) == index

    race(churn)
    shelf.clear()
    gc.collect()
    assert pydemo.alive() == before


def test_cycles_and_the_collector():
    watches = []

    def cycle(index, number):
        note, holder = Note(number), Holder("h")
        note.other, holder.other = holder, note
        if number % 20 == 0:
            watches.append(weakref.ref(note))

    def collect(index, _):
        gc.collect()
        time.sleep(0.001)

    race(cycle, cycle, cycle, collect)
    gc.collect()
    assert watches and all(watch() is None for watch in watches)


def test_instances_that_the_collector_can_see_early():
    """`gc.get_objects()` finds an instance before its value is set: that is an error, never a wild pointer."""
    def make(index, number):
        Note(5)

    def find(index, _):
        for found in gc.get_objects():
            if type(found) is Note:
                try:
                    assert found.level >= 0
                except RuntimeError as error:
                    assert str(error) == "object is not initialized"

    race(make, make, make, find, threads=8)


def test_dicts_that_change_meanwhile():
    table = {index: str(index) for index in range(200)}

    def change(index, number):
        key = (number * 13 + index) % 400
        table[key] = str(key)
        table.pop((key + 200) % 400, None)
        if number % 500 == 0:
            table.clear()

    def look(index, number):
        good, bad = pydemo.matching_items(table)
        assert bad == 0
        found, wrong = pydemo.matching_gets(table, 400)
        assert wrong == 0

    race(change, look)


def test_lists_that_change_meanwhile():
    texts = [str(index) for index in range(100)]

    def change(index, number):
        texts.append(str(number))
        texts[number % 50] = f"{number}!"
        if len(texts) > 200:
            del texts[100:]
        if number % 300 == 0:
            texts.sort()

    def look(index, _):
        assert pydemo.text_length(texts) >= 0  # `sort` empties the list while it works
        try:
            assert all(type(text) is str for text in pydemo.id_objects(texts))
        except IndexError:
            pass  # it shrank between the length and the last item, as the conversion documents
        assert all(type(text) is str for text in pydemo.items_of(texts))

    race(change, look)


def test_sets_that_change_meanwhile():
    numbers = set(range(100))

    def change(index, number):
        numbers.add(number % 300)
        numbers.discard((number * 7) % 300)

    def look(index, _):
        try:
            assert all(type(item) is int for item in pydemo.set_items(numbers))
        except RuntimeError as error:
            assert "changed size during iteration" in str(error)

    race(change, look)


def test_bytearrays_that_change_meanwhile():
    data = bytearray(b"a" * 4096)

    def fill(index, number):
        data[:] = bytes([index]) * (1000 + (number % 7) * 1000)  # resizes it

    def write(index, number):
        try:
            pydemo.bytearray_write(data, 990, b"zz")
            data[:] = b"b" * 3000
        except IndexError:
            pass

    def look(index, _):
        size, agree = pydemo.bytes_agree(data)
        assert size >= 1000

    race(fill, look, write)
    data[:] = b"c" * 5000

    def fill_all(index, number):
        data[:] = bytes([number % 256]) * 5000

    def look_all(index, _):
        assert pydemo.bytes_agree(data) == (5000, True)  # a copy is of one moment

    race(fill_all, look_all)


def test_keyword_dict_that_changes_meanwhile():
    """A constructor binds the values of a dict that another thread keeps changing."""
    keywords = {"x": 1.0, "y": 2.0}

    def change(index, number):
        keywords["x"] = float(number)
        keywords["y"] = float(number) + 0.5

    def call(index, _):
        point = pydemo.call_kw(Point, (), keywords)
        assert point.x >= 0 and point.y >= 0.5

    race(change, call)


def test_static_cells():
    lazy = pydemo.cell_lazy()

    def look(index, number):
        assert pydemo.cell_lazy() is lazy
        assert pydemo.churn_cell(50) == 0

    def exchange(index, number):
        pydemo.cell_set([number])
        assert type(pydemo.cell_get()) is list
        error = pydemo.demo_error_again()
        assert error is pydemo.DemoError

    race(look, exchange)


def test_an_exception_class_that_is_replaced_meanwhile():
    classes = [type(f"E{index}", (ValueError,), {}) for index in range(4)]
    pydemo.adopt_error(classes[0])

    def adopt(index, number):
        pydemo.adopt_error(type("Fresh", (ValueError,), {}))

    def use(index, _):
        with pytest.raises(ValueError, match="adopted failure"):
            pydemo.fail(4)

    race(adopt, use)


def test_errors_belong_to_their_thread():
    def fail(index, number):
        def inner(argument):
            raise KeyError((index, number))

        with pytest.raises(KeyError) as caught:
            pydemo.apply(inner, None)
        assert caught.value.args == ((index, number),)
        with pytest.raises(TypeError, match="missing required argument 'x'"):
            Point()
        with pytest.raises(OverflowError):
            pydemo.add(2**70, 1)
        with pytest.raises(pydemo.DemoError):
            pydemo.mean(memoryview(b"").cast("d"))

    race(fail)


def test_callbacks_from_many_threads():
    def nested(index, number):
        def down(depth):
            return pydemo.nest(down, depth)

        assert down(30) is None
        assert pydemo.apply(lambda it: pydemo.add(it, index), number) == number + index

    race(nested)


def test_buffers_and_exporters():
    array = pydemo.export_ramp("float64", 1000, [1000])

    def view(index, _):
        with memoryview(array) as opened:
            assert len(opened) == 1000 and pydemo.sum_released(opened) == 499500.0
        assert pydemo.mean(pydemo.ramp(10, 10)) == 49.5

    race(view)
    assert pydemo.export_count(array) == 0  # every view was counted and released


def test_copies_of_an_array_that_changes_meanwhile():
    array = memoryview(bytearray(8 * 500)).cast("d")

    def write(index, number):
        for at in range(0, 500, 7):
            array[at] = float(number)

    def copy(index, _):
        assert pydemo.copies_keep_still(array)[1]

    race(write, copy)


def test_detached_threads():
    def leave(index, number):
        assert pydemo.busy_released(500) == expected
        assert pydemo.call_after(0, lambda: number) == number
        assert pydemo.drop_detached([object() for _ in range(4)]) == 4

    def stay(index, _):
        assert sum(pydemo.add(it, 1) for it in range(50)) == 1275
        if index == 1:
            gc.collect()

    expected = pydemo.busy_released(500)
    race(leave, stay)


def test_deep_recursion_in_many_threads():
    """On the Rattle build each thread has a stack of the module's own, of which CPython is told."""
    def down(depth):
        return pydemo.apply(down, depth + 1)

    def nested(depth):
        value = []
        for _ in range(depth):
            value = [value]
        return value

    deep = [nested(100_000), nested(100_000)]

    def dive(index, number):
        with pytest.raises(RecursionError):
            down(0)
        with pytest.raises(RecursionError):
            pydemo.apply(lambda _: deep[0] == deep[1], None)
        assert pydemo.add(index, number) == index + number

    race(dive, threads=8)


def script(source, *arguments, timeout=300):
    folder = os.path.dirname(pydemo.__file__)
    environment = dict(os.environ, PYTHONPATH=os.pathsep.join([folder, os.environ.get("PYTHONPATH", "")]))
    result = subprocess.run([sys.executable, "-X", "faulthandler", "-c", textwrap.dedent(source), *map(str, arguments)], env=environment,
                            capture_output=True, text=True, timeout=timeout)
    assert result.returncode == 0, (result.returncode, result.stdout[-2000:], result.stderr[-4000:])
    return result.stdout


def test_first_use_in_many_threads():
    """Classes and cells are made on first use. Here that is many threads at once, in a fresh process each time: the
    module is loaded from the file under several names, and nothing of it was used before."""
    source = """
        import importlib.machinery, importlib.util, sys, threading
        names, count = ["pydemo", "pydemo2", "pydemo_example"], 24
        start, found, errors = threading.Barrier(count), [], []
        def work(index):
            try:
                name = names[index % 3]
                loader = importlib.machinery.ExtensionFileLoader(name, sys.argv[1])
                start.wait(60)
                module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
                loader.exec_module(module)
                if name == "pydemo":
                    array = module.export_ramp("float64", 3, [3])
                    lazy = module.cell_lazy()
                    found.append((module.Point, type(module.Point.origin()), module.Counter, type(array), module.DemoError, lazy))
                    assert isinstance(module.Point(1, 2) + module.Point(3, 4), module.Point)
                    assert module.Counter(5).increment() == 6
                elif name == "pydemo2":
                    assert module.double(4) == 8
                else:
                    assert module.Point(3.0, 4.0).distance(module.Point.origin()) == 5.0
            except BaseException as error:
                errors.append(repr(error))
        threads = [threading.Thread(target=work, args=(index,)) for index in range(count)]
        [thread.start() for thread in threads]; [thread.join() for thread in threads]
        assert not errors, errors
        assert len(found) == 8 and all(a is b for one in found for a, b in zip(one, found[0])), found
        point = found[0][0]
        assert found[0][1] is point
        print("one class")
    """
    for _ in range(25 if FREE else 3):
        assert script(source, pydemo.__file__).strip() == "one class"


def test_import_from_many_threads():
    source = """
        import sys, threading
        start, seen = threading.Barrier(16), []
        def work():
            start.wait(60)
            import pydemo, pydemo.sub
            seen.append((pydemo, pydemo.sub, pydemo.Point(1).x, pydemo.sub.double(2)))
        threads = [threading.Thread(target=work) for _ in range(16)]
        [thread.start() for thread in threads]; [thread.join() for thread in threads]
        assert len(seen) == 16 and len({id(one[0]) for one in seen}) == len({id(one[1]) for one in seen}) == 1
        assert {one[2:] for one in seen} == {(1.0, 4)}
        print(getattr(sys, "_is_gil_enabled", lambda: True)())
    """
    for _ in range(10 if FREE else 2):
        assert script(source).strip() == str(not FREE)


def test_two_files_in_many_threads(tmp_path):
    """Two copies of the file are two modules, on the Rattle build with a stack each, that call each other."""
    loader = importlib.machinery.ExtensionFileLoader("pydemo", shutil.copy(pydemo.__file__, tmp_path))
    other = importlib.util.module_from_spec(importlib.util.spec_from_loader("pydemo", loader))
    loader.exec_module(other)
    assert other.Point is not Point

    def bounce(index, number):
        first, second = (pydemo, other) if index % 2 else (other, pydemo)
        assert first.apply(lambda it: second.apply(lambda that: first.add(that, 1), it), number) == number + 1
        with pytest.raises(TypeError):
            first.Point(1, 2).distance(second.Point(1, 2))

    race(bounce)


def test_threads_that_end_the_process():
    """Daemon threads are in the extension, attached and detached, while the interpreter goes away. They drop no objects of
    each other: CPython 3.15.3t itself then hangs at exit now and then, also without any extension."""
    source = """
        import threading, time, pydemo
        pair, table = pydemo.Pair(), {1: "1"}
        def loop():
            relay = pydemo.Relay(str)
            while True:
                pydemo.hammer(pair, 100)
                relay(5)
                pydemo.busy_released(1000)
                pydemo.matching_items(table)
        for _ in range(8):
            threading.Thread(target=loop, daemon=True).start()
        time.sleep(0.2)
        print("leaving")
    """
    for _ in range(5 if FREE else 2):
        assert script(source).strip() == "leaving"
