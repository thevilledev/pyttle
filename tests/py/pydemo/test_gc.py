"""GC support of classes with the `dict` flag: they are GC types (Py_TPFLAGS_HAVE_GC) whose
tp_traverse visits the instance dict and the type and whose tp_clear drops the dict, so reference cycles through
the instance dict are collected. Classes without `dict` stay untracked. Demo classes: pydemo.Note (dict, weakref),
pydemo.Holder (dict, weakref, subclass)."""

import gc
import sys
import weakref

import pytest

import pydemo
from pydemo import Holder, Note, Point


@pytest.fixture(autouse=True)
def collected():
    gc.collect()
    yield
    gc.collect()


def test_dict_classes_are_gc_types():
    assert gc.is_tracked(Note()) and gc.is_tracked(Holder())
    assert not gc.is_tracked(Point(1.0, 2.0))
    assert not gc.is_tracked(pydemo.Counter())


def test_traverse_reports_dict_and_type():
    note = Note()
    assert gc.get_referents(note) == [Note]  # no dict yet
    note.extra = 1
    referents = gc.get_referents(note)
    assert Note in referents and note.__dict__ in referents and len(referents) == 2


def test_the_verify_reproduction_collects():
    # a cycle through the instance dict.
    note = pydemo.Note()
    note.me = note
    ref = weakref.ref(note)
    del note
    gc.collect()
    assert ref() is None


def test_cycle_between_two_instances_collects():
    first, second = Holder("a"), Holder("b")
    first.other, second.other = second, first
    refs = [weakref.ref(first), weakref.ref(second)]
    del first, second
    gc.collect()
    assert [ref() for ref in refs] == [None, None]


def test_cycle_through_containers_collects():
    holder = Holder()
    holder.items = [{"back": holder}]
    ref = weakref.ref(holder)
    del holder
    gc.collect()
    assert ref() is None


def test_weakref_callback_runs_on_collection():
    calls = []
    note = Note(3)
    note.me = note
    ref = weakref.ref(note, lambda _: calls.append("gone"))
    del note
    gc.collect()
    assert calls == ["gone"] and ref() is None


def test_python_subclasses_collect():
    class Sub(Holder):
        pass

    class Slotted(Holder):
        __slots__ = ("partner",)

    for cls in (Sub, Slotted):
        before = sys.getrefcount(cls)
        obj = cls("x")
        obj.me = obj  # the base's instance dict
        if cls is Slotted:
            obj.partner = obj  # a slot of the subclass, visited by CPython's subtype_traverse
        ref = weakref.ref(obj)
        del obj
        gc.collect()
        assert ref() is None
        assert sys.getrefcount(cls) == before


def test_clear_breaks_the_cycle_only_for_garbage():
    keep = Holder("kept")
    keep.me = keep
    gc.collect()
    assert keep.me is keep and keep.__dict__ == {"me": keep}
    del keep.me


def test_assigned_dict_takes_part():
    note = Note()
    note.__dict__ = {"self": note}
    ref = weakref.ref(note)
    del note
    gc.collect()
    assert ref() is None


def test_values_and_dict_released_on_plain_dealloc():
    marker = object()
    before = sys.getrefcount(marker)
    note = Note()
    note.marker = marker
    assert sys.getrefcount(marker) == before + 1
    del note
    assert sys.getrefcount(marker) == before


def test_many_cycles_do_not_leak_types_or_memory():
    before = (sys.getrefcount(Note), sys.getrefcount(Holder))
    for _ in range(20_000):
        note = Note()
        note.me = note
        holder = Holder()
        holder.other = note
        note.other = holder
    del note, holder
    gc.collect()
    assert (sys.getrefcount(Note), sys.getrefcount(Holder)) == before


def test_collection_during_deallocation_is_safe():
    # A __del__ of a value in the dict runs gc.collect() while the instance is torn down: the instance must be
    # untracked before its dict is released.
    class Collector:
        def __del__(self):
            gc.collect()

    for _ in range(200):
        note = Note()
        note.collector = Collector()
        note.me = note
        del note
        gc.collect()
    holder = Holder()
    holder.collector = Collector()
    del holder
