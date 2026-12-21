"""Exported arrays and mutable classes, on pydemo's `counter.rt`.

- `NativeArray`: memoryview attributes, zero-copy and writable `np.asarray`, lifetime, the export counter, every
  dtype, request flags, refused shapes.
- `Counter`, a mutable class: setters (also without a getter), `&mut self` methods, the borrow flag under
  re-entrancy, a classmethod on subclasses, an extra method block (`pymethods!`).
- `Note`, a frozen class with an instance dict and a `&self` setter; `PyRef` / `PyRefMut` arguments.
"""

import gc
import pickle
import sys
import weakref

import pytest

import pydemo
from pydemo import Counter, Note

DTYPES = ["float64", "float32", "int64", "int32", "int16", "int8", "uint64", "uint32", "uint16", "uint8", "bool"]
FORMATS = {"float64": ("d", 8), "float32": ("f", 4), "int64": ("l", 8), "int32": ("i", 4), "int16": ("h", 2),
           "int8": ("b", 1), "uint64": ("L", 8), "uint32": ("I", 4), "uint16": ("H", 2), "uint8": ("B", 1),
           "bool": ("?", 1)}


# ---- NativeArray ----------------------------------------------------------------------------------------------

def test_memoryview_attributes():
    array = pydemo.export_grid(2, 3)
    assert type(array).__name__ == "NativeArray" and type(array).__module__ == "pyttle"
    view = memoryview(array)
    assert (view.format, view.itemsize, view.ndim, view.shape, view.strides) == ("d", 8, 2, (2, 3), (24, 8))
    assert not view.readonly and view.c_contiguous and not view.f_contiguous and view.nbytes == 48
    assert view.tolist() == [[0.0, 1.0, 2.0], [1000.0, 1001.0, 1002.0]]
    assert view.obj is array


@pytest.mark.parametrize("dtype", DTYPES)
def test_every_dtype_through_memoryview(dtype):
    view = memoryview(pydemo.export_ramp(dtype, 6, [3, 2]))
    assert (view.format, view.itemsize) == FORMATS[dtype]
    assert view.shape == (3, 2) and view.strides == (2 * FORMATS[dtype][1], FORMATS[dtype][1])
    expected = [[bool(i % 2) for i in row] for row in ((0, 1), (2, 3), (4, 5))] if dtype == "bool" else \
        [[0, 1], [2, 3], [4, 5]]
    assert view.tolist() == expected


@pytest.mark.parametrize("dtype", DTYPES)
def test_every_dtype_through_numpy(dtype):
    np = pytest.importorskip("numpy")
    array = np.asarray(pydemo.export_ramp(dtype, 12, [2, 3, 2]))
    assert array.dtype == np.dtype(dtype) and array.shape == (2, 3, 2)
    expected = np.arange(12) % 2 == 1 if dtype == "bool" else np.arange(12).astype(dtype)
    assert (array.ravel() == expected).all()


def test_numpy_view_is_zero_copy_and_writable():
    np = pytest.importorskip("numpy")
    exporter = pydemo.export_grid(3, 4)
    first = np.asarray(exporter)
    second = np.asarray(exporter)
    assert not first.flags.owndata and first.flags.writeable and first.flags.c_contiguous
    assert np.shares_memory(first, second)
    first[2, 3] = -5.0
    assert second[2, 3] == -5.0 and memoryview(exporter)[2, 3] == -5.0
    assert first.base is not None


def test_array_outlives_the_python_name():
    np = pytest.importorskip("numpy")
    array = np.asarray(pydemo.export_grid(100, 100))
    gc.collect()
    assert array[99, 99] == 99 * 1000 + 99 and array.sum() == sum(r * 1000 * 100 + 4950 for r in range(100))
    exporter = weakref.ref(array.base) if hasattr(array.base, "__weakref__") else None
    del array
    gc.collect()
    assert exporter is None or exporter() is None


def test_export_counter():
    array = pydemo.export_ramp("int32", 4, [4])
    assert array.exports == 0 and pydemo.export_count(array) == 0
    first = memoryview(array)
    second = memoryview(array)
    assert array.exports == 2 and pydemo.export_count(array) == 2
    first.release()
    assert array.exports == 1
    del second
    gc.collect()
    assert array.exports == 0
    with memoryview(array) as view:
        assert array.exports == 1 and view[3] == 3
    assert array.exports == 0


def test_export_counter_with_numpy():
    np = pytest.importorskip("numpy")
    exporter = pydemo.export_grid(2, 2)
    arrays = [np.asarray(exporter) for _ in range(5)]
    assert exporter.exports == 5
    del arrays
    gc.collect()
    assert exporter.exports == 0
    refs = sys.getrefcount(exporter)
    for _ in range(1000):
        np.asarray(exporter).sum()
    assert sys.getrefcount(exporter) == refs and exporter.exports == 0


def test_zero_d_and_empty_arrays():
    scalar = memoryview(pydemo.export_ramp("float64", 1, []))
    assert scalar.ndim == 0 and scalar.shape == () and scalar.tolist() == 0.0
    empty = memoryview(pydemo.export_ramp("int16", 0, [0, 3]))
    assert empty.shape == (0, 3) and empty.nbytes == 0 and empty.tolist() == []
    np = pytest.importorskip("numpy")
    assert np.asarray(pydemo.export_ramp("float64", 1, [])).shape == ()
    assert np.asarray(pydemo.export_ramp("int16", 0, [0, 3])).shape == (0, 3)


def test_request_flags():
    np = pytest.importorskip("numpy")
    column = pydemo.export_ramp("float64", 3, [3, 1])
    assert memoryview(column).f_contiguous  # one axis longer than 1: both orders
    assert np.asfortranarray(np.asarray(column)).shape == (3, 1)
    flat = memoryview(pydemo.export_grid(2, 3)).cast("B")
    assert flat.format == "B" and flat.nbytes == 48
    assert bytes(memoryview(pydemo.export_ramp("uint8", 4, [2, 2])))  == b"\x00\x01\x02\x03"


def test_refused_shapes_and_sizes():
    with pytest.raises(ValueError, match="array shape does not match the number of items"):
        pydemo.export_ramp("int8", 5, [2, 3])
    with pytest.raises(ValueError, match="array shape is too large"):
        pydemo.export_ramp("int8", 0, [2**40, 2**40, 0])
    with pytest.raises(ValueError, match="array has more than 64 dimensions"):
        pydemo.export_ramp("int8", 1, [1] * 65)
    assert memoryview(pydemo.export_ramp("int8", 1, [1] * 64)).ndim == 64
    with pytest.raises(MemoryError):
        pydemo.export_ramp("float64", 2**61, [2**61])
    with pytest.raises(ValueError, match="unknown dtype"):
        pydemo.export_ramp("complex128", 1, [1])
    with pytest.raises(TypeError, match="cannot create 'pyttle.NativeArray' instances"):
        type(pydemo.export_grid(1, 1))()


def test_exporter_is_not_picklable_and_not_weakrefable():
    array = pydemo.export_grid(1, 1)
    with pytest.raises(TypeError):
        pickle.dumps(array)
    with pytest.raises(TypeError):
        weakref.ref(array)


# ---- Counter: a mutable class ---------------------------------------------------------------------------------

def test_counter_getters_setters_and_methods():
    counter = Counter(5, step=2)
    assert (counter.value, counter.step, len(counter), repr(counter)) == (5, 2, 0, "Counter(5, step=2)")
    assert counter.increment() == 7 and counter.increment(times=3) == 13 and counter.peek() == 13
    counter.value = 1
    counter.step = -1
    assert counter.increment(2) == -1 and counter.history() == [5, 7, 13, 1] and counter[1] == 7
    assert counter.undo() == 1 and counter.value == 1 and len(counter) == 3
    assert Counter.limit() == 2**63 - 1 and Counter.value.__doc__ == "The current value."


def test_setter_errors():
    counter = Counter()
    with pytest.raises(ValueError, match="^step must not be zero$"):
        counter.step = 0
    assert counter.step == 1
    with pytest.raises(AttributeError, match="^cannot delete attribute$"):
        del counter.value
    with pytest.raises(TypeError):
        counter.value = "seven"
    with pytest.raises(OverflowError):
        counter.value = 2**63
    assert counter.value == 0 and counter.history() == []
    with pytest.raises(AttributeError):
        counter.peek = 3  # a method, not a property
    with pytest.raises(AttributeError):
        counter.anything = 1  # no instance dict


def test_setter_without_getter():
    counter = Counter(3)
    counter.increment()
    counter.restart = 10
    assert counter.value == 10 and counter.history() == []
    with pytest.raises(AttributeError, match="not readable"):
        counter.restart


def test_method_errors_keep_the_value():
    counter = Counter(2**62, step=2**62)
    with pytest.raises(OverflowError, match="counter overflow"):
        counter.increment(2)
    assert counter.value == 2**62 and counter.history() == []
    with pytest.raises(IndexError, match="nothing to undo"):
        counter.undo()
    with pytest.raises(IndexError):
        counter[5]
    with pytest.raises(TypeError):
        counter.increment("x")
    counter.step = 1  # the borrow was given back after each error
    assert counter.increment() == 2**62 + 1


def test_borrow_flag_under_reentrancy():
    counter = Counter(4)
    with pytest.raises(RuntimeError, match="^already mutably borrowed$"):
        counter.apply(lambda other: other.peek(), counter)
    with pytest.raises(RuntimeError, match="^already mutably borrowed$"):
        counter.apply(lambda other: other.value, counter)
    with pytest.raises(RuntimeError, match="^already borrowed$"):
        counter.observe(lambda other: other.increment(), counter)
    with pytest.raises(RuntimeError, match="^already borrowed$"):
        counter.observe(lambda other: setattr(other, "value", 1), counter)
    with pytest.raises(RuntimeError, match="^already mutably borrowed$"):
        counter.apply(lambda other: other == other, counter)  # not NotImplemented, then identity
    with pytest.raises(RuntimeError, match="^already mutably borrowed$"):
        counter.apply(lambda other: other < Counter(9), counter)
    assert counter.observe(lambda other: (other.peek(), other.value, repr(other)), counter) == (4, 4, "Counter(4, step=1)")
    assert counter.observe(lambda other: other == Counter(4), counter)
    assert counter.apply(lambda other: other, Counter(1)).value == 1  # another object is free
    assert counter.increment() == 5  # every guard was released
    nested = counter.observe(lambda a: counter.observe(lambda b: b.peek(), counter), counter)
    assert nested == 5


def test_comparisons_and_hashing():
    assert Counter(1) == Counter(1) and Counter(1) != Counter(2) and Counter(1) < Counter(2) <= Counter(2)
    counter = Counter(3)
    assert counter == counter and not counter < counter
    assert (Counter(1) == 1) is False and Counter(1) != "x"
    with pytest.raises(TypeError):
        Counter(1) < 2
    with pytest.raises(TypeError, match="unhashable"):
        hash(counter)


def test_classmethod():
    counter = Counter.starting_at(9)
    assert type(counter) is Counter and counter.value == 9 and counter.step == 1
    assert Counter(1).starting_at(value=2).value == 2
    assert Counter.class_name() == "Counter"
    with pytest.raises(TypeError, match="missing required argument 'value'"):
        Counter.starting_at()
    assert isinstance(Counter.__dict__["starting_at"], classmethod) or callable(Counter.starting_at)


def test_subclass_of_a_mutable_class():
    class Sub(Counter):
        def twice(self):
            self.increment()
            return self.increment()

    sub = Sub(1)
    assert sub.twice() == 3 and isinstance(sub, Counter)
    made = Sub.starting_at(7)
    assert type(made) is Sub and made.twice() == 9
    assert Sub.class_name() == "Sub"
    sub.value = 10
    assert sub.value == 10 and sub.history()[-1] == 3
    sub.extra = 1  # a Python subclass has its own dict
    with pytest.raises(RuntimeError, match="^already borrowed$"):
        sub.apply(lambda other: other.twice(), sub)
    alive = weakref.ref(sub)
    del sub
    gc.collect()
    assert alive() is None


def test_extra_method_block():
    counter = Counter(1)
    counter.increment()
    assert counter.history() == [1] and counter[0] == 1 and counter.undo() == 1
    assert Counter.history.__doc__ == "The earlier values, oldest first."
    for name in ("history", "undo", "__getitem__", "increment", "peek"):
        assert name in Counter.__dict__


def test_value_of_a_mutable_class_is_not_handed_out_unguarded():
    with pytest.raises(TypeError, match="mutable class"):
        pydemo.counter_payload(Counter(1))
    with pytest.raises(TypeError, match="wrong type"):
        pydemo.counter_payload(Note())


# ---- PyRef / PyRefMut arguments -------------------------------------------------------------------------------

def test_pyref_arguments():
    a, b = Counter(2), Counter(3)
    assert pydemo.counter_total(a, b) == 5 and pydemo.counter_total(a, a) == 4
    assert pydemo.counter_bump(a) == 3 and pydemo.counter_bump(a, by=4) == 7
    pydemo.counter_swap(a, b)
    assert (a.value, b.value) == (3, 7)
    with pytest.raises(RuntimeError, match="already borrowed"):
        pydemo.counter_swap(a, a)
    assert a.value == 3 and pydemo.counter_bump(a) == 4  # the first guard was released
    with pytest.raises(TypeError, match="argument 'counter'"):
        pydemo.counter_bump(Note())
    with pytest.raises(TypeError, match="argument 'b'"):
        pydemo.counter_total(a, 3)
    with pytest.raises(RuntimeError, match="already mutably borrowed"):
        a.apply(lambda other: pydemo.counter_total(other, other), a)


# ---- Note: a frozen class with an instance dict ----------------------------------------------------------------

def test_dict_flag_and_frozen_setter():
    note = Note(3)
    note.level = 5
    note.extra = [1]
    assert note.level == 5 and note.extra == [1] and note.__dict__ == {"extra": [1]} and vars(note) is note.__dict__
    note.__dict__ = {"other": 2}
    assert note.other == 2 and not hasattr(note, "extra")
    with pytest.raises(TypeError):
        note.__dict__ = 3
    with pytest.raises(ValueError, match="must not be negative"):
        note.level = -1
    assert note.level == 5
    del note.other
    assert note.__dict__ == {}
    assert weakref.ref(note)() is note


def test_dict_is_released():
    class Payload:
        pass

    note = Note()
    payload = Payload()
    note.payload = payload
    alive = weakref.ref(payload)
    del payload
    assert alive() is not None
    del note
    gc.collect()
    assert alive() is None


# ---- framework follow-ups --------------------------------------------------------------------------------------

def test_wrong_type_names_the_module_of_foreign_types():
    np = pytest.importorskip("numpy")
    with pytest.raises(TypeError, match="expected bool, got numpy.bool"):
        pydemo.id_bool(np.True_)
    with pytest.raises(TypeError, match="expected bool, got int$"):
        pydemo.id_bool(1)
