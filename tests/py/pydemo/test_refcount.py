"""Reference counts and memory: no call leaks or over-releases a reference, on the
success and on the error paths."""

import gc
import os
import resource
import sys

import pytest

import pydemo
from pydemo import Point, Tag

N = 100_000
CHECKED = os.environ.get("PYTTLE_CHECKED", "") not in ("", "0")


def refcounts(objects):
    return [sys.getrefcount(item) for item in objects]


# The singletons are immortal from 3.12 on (their counts never change there). Before that None's count drifts
# with the interpreter's own bookkeeping (it went down by 5 over 10**5 calls on 3.11), so None is watched only
# from 3.12 on; True, False and NotImplemented do not drift, and 3.11 is the one place where a leak of them shows.
SINGLETONS = [True, False, NotImplemented] + ([None] if sys.version_info >= (3, 12) else [])


def watched(*extra):
    return SINGLETONS + [int, str, Point, Tag, pydemo.DemoError, ValueError, TypeError, KeyError,
                         SystemError] + list(extra)


def check_calls(call, *extra):
    objects = watched(*extra)
    call()  # warm caches (type creation, interned names)
    gc.collect()
    before = refcounts(objects)
    for _ in range(N):
        call()
    gc.collect()
    after = refcounts(objects)
    assert after == before, [(repr(item), b, a) for item, b, a in zip(objects, before, after) if a != b]


def swallow(call, kind):
    def run():
        try:
            call()
        except kind:
            pass
    return run


ARG = "an argument string"
FUNC = len
LIST = [1, 2, 3]
DICT = {"a": 1}


@pytest.mark.parametrize(
    "name, call",
    [
        ("add", lambda: pydemo.add(1, b=2)),
        ("greet", lambda: pydemo.greet(ARG, None)),
        ("apply", lambda: pydemo.apply(FUNC, LIST)),
        ("describe", lambda: pydemo.describe(LIST)),
        ("get_item", lambda: pydemo.get_item(DICT, "a")),
        ("set_item", lambda: pydemo.set_item(DICT, "b", ARG)),
        ("get_attr", lambda: pydemo.get_attr(ARG, "upper")),
        ("call_kw", lambda: pydemo.call_kw(dict, (), DICT)),
        ("items_of", lambda: pydemo.items_of(LIST)),
        ("make_dict", lambda: pydemo.make_dict(("a", "b"))),
        ("dict_items", lambda: pydemo.dict_items(DICT, "a")),
        ("tuple_get", lambda: pydemo.tuple_get((ARG, 2), 0)),
        ("bytes_ops", lambda: pydemo.bytes_ops(b"abc")),
        ("compare", lambda: pydemo.compare(1, 2, 2)),
        ("raw_pair", lambda: pydemo.raw_pair(ARG)),
        ("raw_count", lambda: pydemo.raw_count(ARG, ARG)),
        ("demo_error_again", lambda: pydemo.demo_error_again()),
        ("catch_value", lambda: pydemo.catch_value(lambda: pydemo.fail(1))),
    ],
)
def test_functions(name, call):
    check_calls(call, ARG, FUNC, LIST, DICT)


@pytest.mark.parametrize(
    "name, call",
    [
        ("fail", swallow(lambda: pydemo.fail(1), ValueError)),
        ("builtin", swallow(lambda: pydemo.raise_exc(2, ARG), TypeError)),
        ("uncreated", swallow(lambda: pydemo.fail(5), SystemError)),
        ("fetch_empty", swallow(pydemo.fetch_empty, SystemError)),
        ("with_cause", swallow(pydemo.with_cause, RuntimeError)),
        ("os_error", swallow(lambda: pydemo.os_error_code(2), OSError)),
        ("binder", swallow(lambda: pydemo.add(1, c=ARG), TypeError)),
        ("conversion", swallow(lambda: pydemo.add(ARG, 1), TypeError)),
        ("callback", swallow(lambda: pydemo.apply(FUNC, 3), TypeError)),
        ("get_item", swallow(lambda: pydemo.get_item(DICT, ARG), KeyError)),
        ("raw_null", swallow(lambda: pydemo.raw_null(ARG), SystemError)),
    ],
)
def test_error_paths(name, call):
    check_calls(call, ARG, FUNC, LIST, DICT)


POINT = Point(1.0, 2.0)
TAG = Tag("t", 3)


@pytest.mark.parametrize(
    "name, call",
    [
        ("new", lambda: Point(1.0, y=2.0)),
        ("getter", lambda: POINT.x),
        ("method", lambda: POINT.distance(POINT)),
        ("method returning instance", lambda: POINT.moved(dy=1.0)),
        ("static", lambda: Point.origin()),
        ("repr", lambda: repr(POINT)),
        ("hash", lambda: hash(POINT)),
        ("eq", lambda: POINT == POINT),
        ("eq other type", lambda: POINT == ARG),
        ("add", lambda: POINT + POINT),
        ("radd", lambda: 1.0 + POINT),
        ("tag protocol", lambda: (len(TAG), TAG[1], 2 in TAG, TAG(2), list(TAG), int(TAG), str(TAG), TAG < TAG)),
        ("point_of", lambda: pydemo.point_of(Point, 1.0, 2.0)),
        ("frozen", lambda: pydemo.frozen_check(pydemo.frozen(3))),
        ("new error", swallow(lambda: Point(float("nan")), ValueError)),
        ("method error", swallow(lambda: POINT.distance(ARG), TypeError)),
        ("binary NotImplemented", swallow(lambda: POINT + ARG, TypeError)),
        ("uninit", swallow(pydemo._selftest_uninit, RuntimeError)),
        ("point_of error", swallow(lambda: pydemo.point_of(int, 1.0, 2.0), TypeError)),
    ],
)
def test_instances(name, call):
    check_calls(call, ARG, POINT, TAG)


COUNTER = pydemo.Counter(1)
NOTE = pydemo.Note(1)
ARRAY = pydemo.export_grid(2, 3)


def set_value(target, name, value):
    setattr(target, name, value)


def counter_with_history():
    """A counter of its own: COUNTER's history grows by one entry per call of the case "&mut method"."""
    counter = pydemo.Counter()
    counter.increment()
    counter.increment()
    return counter


@pytest.mark.parametrize(
    "name, call",
    [
        ("mutable new", lambda: pydemo.Counter(1, step=2)),
        ("mutable getter", lambda: COUNTER.value),
        ("setter", lambda: set_value(COUNTER, "step", 2)),
        ("setter without getter", lambda: set_value(COUNTER, "restart", 1)),
        ("&mut method", lambda: COUNTER.increment(0)),
        ("classmethod", lambda: pydemo.Counter.starting_at(3)),
        ("extra block", lambda counter=counter_with_history(): counter.history()),
        ("reentrant borrow refused", swallow(lambda: COUNTER.apply(lambda c: c.peek(), COUNTER), RuntimeError)),
        ("setter error", swallow(lambda: set_value(COUNTER, "step", 0), ValueError)),
        ("setter conversion error", swallow(lambda: set_value(COUNTER, "step", ARG), TypeError)),
        ("delete refused", swallow(lambda: delattr(COUNTER, "value"), AttributeError)),
        ("pyref arguments", lambda: pydemo.counter_total(COUNTER, COUNTER)),
        ("pyrefmut conflict", swallow(lambda: pydemo.counter_swap(COUNTER, COUNTER), RuntimeError)),
        ("frozen setter and dict", lambda: (set_value(NOTE, "level", 2), set_value(NOTE, "extra", ARG), NOTE.__dict__)),
        ("export", lambda: memoryview(ARRAY).tolist()),
        ("new exporter", lambda: memoryview(pydemo.export_ramp("int8", 4, [2, 2])).release()),
    ],
)
def test_mutable_classes_and_exporters(name, call):
    check_calls(call, ARG, COUNTER, NOTE, ARRAY, pydemo.Counter, pydemo.Note)
    assert ARRAY.exports == 0


BAG = pydemo.Bag()
HOLDER = pydemo.Holder("5")
SEQ = pydemo.Seq([1, 2, 3])
SET = {1, 2}
SLICE = slice(1, None, 2)


@pytest.mark.parametrize(
    "name, call",
    [
        ("maps", lambda: (pydemo.id_btreemap({ARG: 1}), pydemo.id_hashmap({1: [2.0]}), pydemo.word_counts(ARG))),
        ("sets", lambda: (pydemo.id_btreeset(SET), pydemo.id_hashset({ARG}), pydemo.set_facts(SET, ARG))),
        ("pyset", lambda: (pydemo.set_of([ARG, 1], True), pydemo.set_add(set(), ARG), pydemo.set_items(SET))),
        ("slice", lambda: (pydemo.slice_indices(SLICE, 5), pydemo.make_slice(1, 2), SEQ[0:2], SEQ[1])),
        ("iterator", lambda: (pydemo.iter_sum(LIST), pydemo.iter_take(LIST, 2), list(SEQ), pydemo.iter_of(LIST))),
        ("varargs", lambda: pydemo.collect(1, ARG, LIST, b=2, key=ARG)),
        ("varargs in classes", lambda: (pydemo.Bag(ARG, key=ARG), BAG.mix(1, ARG, k=ARG), BAG(ARG, a=ARG))),
        ("forward", lambda: pydemo.forward(FUNC, LIST)),
        ("keyword names", lambda: (pydemo.type(ARG), pydemo.match(ARG, **{"where": ARG}))),
        ("result", lambda: (pydemo.parse_count("12"), HOLDER.count(), hash(HOLDER))),
        ("result error", swallow(lambda: pydemo.parse_count(ARG), ValueError)),
        ("result error in slot", swallow(lambda: hash(pydemo.Holder(ARG)), ValueError)),
        ("varargs binder error", swallow(lambda: pydemo.tail(ARG), TypeError)),
        ("map conversion error", swallow(lambda: pydemo.id_btreemap({ARG: ARG}), TypeError)),
        ("depth guard", swallow(lambda: pydemo.reenter(pydemo.reenter, pydemo.reenter), TypeError)),
        ("gc cycle", lambda: setattr(pydemo.Holder(), "me", HOLDER)),
    ],
)
def test_containers_and_wrappers(name, call):
    check_calls(call, ARG, FUNC, LIST, BAG, HOLDER, SEQ, SET, SLICE, pydemo.Bag, pydemo.Holder, pydemo.Seq)


@pytest.mark.skipif(not CHECKED, reason="only checked mode turns a value with a pending error into an error")
def test_pending_error_path():
    check_calls(swallow(pydemo.pending_and_value, SystemError))


def test_subclass_type_refcount():
    class Sub(Point):
        __slots__ = ()

    check_calls(lambda: (Sub(1.0), pydemo.point_of(Sub, 1.0, 2.0)), Sub)


def test_objcell_set_twice_releases_first_value():
    first = object()
    second = object()
    base_first = sys.getrefcount(first)
    pydemo.cell_set(first)
    assert sys.getrefcount(first) == base_first + 1
    assert pydemo.cell_get() is first
    pydemo.cell_set(second)
    assert sys.getrefcount(first) == base_first
    assert pydemo.cell_get() is second
    lazy = pydemo.cell_lazy()
    assert pydemo.cell_lazy() is lazy and lazy == []


def rss_kib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def test_memory_bound_over_many_instances():
    for _ in range(100_000):
        Point(1.0, 2.0)
    gc.collect()
    start = rss_kib()
    for index in range(1_000_000):
        point = Point(float(index), 2.0)
        point.moved(1.0)
        Tag("x", index)
    gc.collect()
    # ru_maxrss only grows; a leak of even 16 bytes per object would add 16 MB here.
    assert rss_kib() - start < 8 * 1024
