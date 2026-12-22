"""Buffers: the dtype rules (`_selftest_dtype`), every numpy dtype accepted or refused by each
Element, shapes (0-d, empty, n-d), strided / Fortran / big-endian / unaligned / read-only exports, the standard
library exporters, object arrays in and out, bool items, RawBuffer, the overlap rule, and the release of the
export on every error path. The numpy-free tests run on every interpreter."""

import array
import ctypes
import sys

import pytest

import pydemo
from pydemo import Point

KINDS = ["float64", "float32", "int64", "uint64", "int32", "uint32", "int16", "uint16", "int8", "uint8", "bool", "object"]

# The abi3t flavor gives out no items of object arrays: another thread may replace one while it is read.
OBJECTS = pydemo.flavor() == "abi3"
needs_objects = pytest.mark.skipif(not OBJECTS, reason="abi3t refuses object arrays")

DTYPE_CASES = [
    ("d", 8, "float64"), ("f", 4, "float32"), ("e", 2, "other"), ("g", 16, "other"),
    ("l", 8, "int64"), ("q", 8, "int64"), ("n", 8, "int64"), ("l", 4, "int32"), ("=l", 4, "int32"),
    ("L", 8, "uint64"), ("Q", 8, "uint64"), ("N", 8, "uint64"), ("i", 4, "int32"), ("I", 4, "uint32"),
    ("h", 2, "int16"), ("H", 2, "uint16"), ("b", 1, "int8"), ("B", 1, "uint8"), ("", 1, "uint8"),
    ("?", 1, "bool"), ("O", 8, "object"), ("O", 4, "other"), ("@d", 8, "float64"), ("=d", 8, "float64"),
    ("<d", 8, "float64"), ("|B", 1, "uint8"), (">d", 8, "other"), ("!i", 4, "other"), ("Zd", 16, "other"),
    ("3w", 12, "other"), ("T{d:x:}", 8, "other"), ("c", 1, "other"), ("P", 8, "other"), ("d", 4, "other"),
    ("dd", 16, "other"), ("@", 1, "other"), ("i", 3, "other"),
]


@pytest.mark.parametrize("format, itemsize, name", DTYPE_CASES)
def test_dtype_rules(format, itemsize, name):
    assert pydemo._selftest_dtype(format, itemsize) == name


def test_standard_library_exporters():
    assert pydemo.mean(array.array("d", [1.0, 2.0, 6.0])) == 3.0
    assert pydemo.accepts("int32", array.array("i", [1, 2])) == (2, 1, [2], False)
    assert pydemo.accepts("uint8", bytearray(b"abc")) == (3, 1, [3], False)
    assert pydemo.accepts("uint8", b"abc") == (3, 1, [3], True)
    assert pydemo.accepts("float64", memoryview(array.array("d", [1.0]))) == (1, 1, [1], False)
    assert pydemo.accepts("int16", memoryview(bytearray(8)).cast("h", (2, 2))) == (4, 2, [2, 2], False)
    with pytest.raises(TypeError, match='buffer has format "B" and item size 1, expected float64'):
        pydemo.mean(bytearray(16))
    for bad in ([1.0], "abc", None, 3.0):
        with pytest.raises(TypeError):
            pydemo.mean(bad)


def test_writable_requests():
    data = bytearray(16)
    assert pydemo.fill_halves(memoryview(data).cast("d")) == 2
    assert memoryview(data).cast("d").tolist() == [0.5, 1.5]
    with pytest.raises(BufferError):
        pydemo.fill_halves(bytes(16))
    with pytest.raises((BufferError, TypeError)):
        pydemo.fill_halves(memoryview(bytes(16)).cast("d"))
    values = array.array("d", [1.0, 2.0])
    assert pydemo.double_in_place(values) == 2 and values.tolist() == [2.0, 4.0]
    ints = array.array("i", [3])
    assert pydemo.double_in_place(ints) == 1 and ints[0] == 6
    with pytest.raises(TypeError, match="cannot double dtype uint8"):
        pydemo.double_in_place(bytearray(2))


def test_export_released_on_every_error_path():
    data = bytearray(16)
    for call in (
        lambda: pydemo.mean(data),                       # wrong dtype
        lambda: pydemo.accepts("int64", data),
        lambda: pydemo.mean(memoryview(data).cast("d")[0:0]),  # an error raised after the view was taken
        lambda: pydemo.add_into(memoryview(data).cast("d"), memoryview(data).cast("d"), memoryview(data).cast("d")),
        lambda: pydemo.double_in_place(data),
    ):
        with pytest.raises(Exception):
            call()
        data.extend(b"")  # BufferError if an export were still held
    data.extend(bytes(8))
    assert len(data) == 24


def test_overlap_rule_without_numpy():
    data = array.array("d", [1.0, 2.0, 3.0])
    with pytest.raises(ValueError, match="output overlaps an input"):
        pydemo.add_into(data, array.array("d", [0.0] * 3), data)
    whole = bytearray(48)
    view = memoryview(whole).cast("d")
    with pytest.raises(ValueError, match="output overlaps an input"):
        pydemo.add_into(view[0:3], view[0:3], view[2:5])
    assert pydemo.add_into(view[0:3], view[0:3], view[3:6]) == 3  # adjacent ranges share no byte
    out = array.array("d", [0.0] * 3)
    assert pydemo.add_into(data, data, out) == 3 and out.tolist() == [2.0, 4.0, 6.0]
    with pytest.raises(ValueError, match="lengths differ"):
        pydemo.add_into(data, data, array.array("d", [0.0]))


def test_raw_buffer_without_numpy():
    info = pydemo.raw_info(array.array("h", [1, 2, 3]), False)
    assert info == ((b"h", 2, "int16"), ([3], False), (6, True))
    assert pydemo.raw_info(b"xy", False) == ((b"B", 1, "uint8"), ([2], True), (2, True))
    with pytest.raises(BufferError):
        pydemo.raw_info(b"xy", True)
    assert pydemo.total(array.array("b", [-1, -2])) == -3.0
    assert pydemo.total(array.array("Q", [2**63])) == float(2**63)


def numpy():
    return pytest.importorskip("numpy")


NUMPY_KINDS = {
    "float64": "f8", "float32": "f4", "int64": "i8", "uint64": "u8", "int32": "i4", "uint32": "u4",
    "int16": "i2", "uint16": "u2", "int8": "i1", "uint8": "u1", "bool": "?", "object": "O",
}


def test_every_numpy_dtype_against_every_element():
    np = numpy()
    extra = ["f2", "c16", "U3", "S3", "f16" if hasattr(np, "float128") else "f8", np.longlong, np.ulonglong, np.intp]
    for dtype in list(NUMPY_KINDS.values()) + extra:
        values = np.zeros(4, dtype=dtype)
        name = np.dtype(dtype)
        expected = pydemo._selftest_dtype(memoryview(values).format, values.itemsize)
        for kind in KINDS if OBJECTS else KINDS[:-1]:
            if kind == expected:
                assert pydemo.accepts(kind, values) == (4, 1, [4], False), (dtype, kind)
            else:
                with pytest.raises(TypeError, match="buffer has format"):
                    pydemo.accepts(kind, values)
        if name.kind in "fiub" and name.itemsize <= 8 and name.char != "e":
            assert pydemo.total(np.arange(4).astype(dtype)) == float(np.arange(4).astype(dtype).sum())


def test_numpy_shapes():
    np = numpy()
    assert pydemo.accepts("float64", np.float64(2.0)) == (1, 0, [], True)  # a numpy scalar: read-only 0-d
    assert pydemo.accepts("float64", np.array(3.0)) == (1, 0, [], False)
    assert pydemo.accepts("float64", np.zeros((0, 3))) == (0, 2, [0, 3], False)
    assert pydemo.accepts("int32", np.zeros((2, 3, 4), dtype="i4")) == (24, 3, [2, 3, 4], False)
    with pytest.raises(pydemo.DemoError):
        pydemo.mean(np.zeros(0))
    assert pydemo.mean(np.arange(10.0).reshape(2, 5)) == 4.5


def test_numpy_layouts_refused_by_typed_views():
    np = numpy()
    with pytest.raises(ValueError, match="not C-contiguous"):
        pydemo.mean(np.zeros((4, 4))[:, ::2])
    with pytest.raises(ValueError, match="not C-contiguous"):
        pydemo.mean(np.asfortranarray(np.zeros((3, 2))))
    with pytest.raises(TypeError, match='buffer has format ">d"'):
        pydemo.mean(np.zeros(3, dtype=">f8"))
    unaligned = np.frombuffer(bytearray(17), "f8", offset=1)
    assert memoryview(unaligned).format == "=d"
    with pytest.raises(ValueError, match="buffer is not aligned"):
        pydemo.mean(unaligned)
    readonly = np.zeros(3)
    readonly.flags.writeable = False
    assert pydemo.mean(readonly) == 0.0 and pydemo.accepts("float64", readonly)[3] is True
    with pytest.raises(ValueError, match="read-only"):
        pydemo.fill_halves(readonly)
    with pytest.raises(ValueError):
        pydemo.mean(np.zeros(3, dtype="M8[s]"))
    assert pydemo.mean(np.ascontiguousarray(np.zeros((4, 4))[:, ::2])) == 0.0


def test_numpy_writable_outputs():
    np = numpy()
    out = np.empty((2, 3))
    assert pydemo.fill_halves(out) == 6 and out[1, 2] == 5.5
    a, b, result = np.arange(4.0), np.ones(4), np.zeros(4)
    assert pydemo.add_into(a, b, result) == 4 and result.tolist() == [1.0, 2.0, 3.0, 4.0]
    with pytest.raises(ValueError, match="output overlaps an input"):
        pydemo.add_into(a, b, a)
    with pytest.raises(ValueError, match="output overlaps an input"):
        pydemo.add_into(a[:3], b[:3], a[1:])
    raw = pydemo.ramp_bytes(5)
    values = np.frombuffer(raw, dtype=np.float64)
    assert type(raw) is bytearray and values.tolist() == [0.0, 1.0, 2.0, 3.0, 4.0] and values.flags.writeable
    assert np.frombuffer(pydemo.ramp_bytes(0), dtype=np.float64).shape == (0,)


def test_bool_items():
    np = numpy()
    flags = np.array([True, False, True, True])
    assert pydemo.count_true(flags) == 3
    weird = np.frombuffer(bytes([0, 2, 255, 1]), dtype=np.uint8).view(np.bool_)  # bytes other than 0 and 1
    assert pydemo.count_true(weird) == 3
    out = np.ones(5, dtype=bool)
    assert pydemo.alternate(out) == 5 and out.tolist() == [True, False, True, False, True]
    assert out.view(np.uint8).tolist() == [1, 0, 1, 0, 1]
    with pytest.raises(TypeError):
        pydemo.count_true(np.zeros(3, dtype=np.uint8))
    assert pydemo.total(flags) == 3.0


@needs_objects
def test_object_arrays_in():
    np = numpy()
    items = np.array([1, "a", None, Point(1, 2), 2.5], dtype=object)
    assert pydemo.kinds(items) == ["int", "str", "NoneType", "Point", "float"]
    assert pydemo.object_counts(np.empty(3, dtype=object)) == (0, 3)
    nulls = np.empty(4, dtype=object)
    before = sys.getrefcount(None)
    ctypes.memset(nulls.ctypes.data, 0, nulls.nbytes)  # numpy fills with None; write NULL pointers by hand
    assert pydemo.object_counts(nulls) == (4, 0) and pydemo.kinds(nulls) == ["NULL"] * 4
    assert pydemo.kinds(np.empty((2, 2), dtype=object)) == ["NoneType"] * 4
    with pytest.raises(TypeError):
        pydemo.kinds(np.zeros(3))
    nulls[:] = None  # numpy releases what it holds; the NULLs are skipped
    del nulls
    assert sys.getrefcount(None) >= before - 4


@pytest.mark.skipif(OBJECTS, reason="abi3 reads object arrays")
def test_object_arrays_are_refused():
    np = pytest.importorskip("numpy")
    items = np.array([1, "a", None], dtype=object)
    for call in (pydemo.kinds, pydemo.object_counts, pydemo.fill_points, lambda it: pydemo.accepts("object", it)):
        with pytest.raises(TypeError, match="arrays of objects cannot be read safely while other threads run"):
            call(items)
    assert items.tolist() == [1, "a", None]
    assert pydemo.raw_info(items, False)[0] == (b"O", 8, "object")  # that it is one can be seen


@needs_objects
def test_object_arrays_out():
    np = numpy()
    objects = np.empty(4, dtype=object)
    before = sys.getrefcount(None)
    filled = pydemo.fill_points(objects)
    after = sys.getrefcount(None)  # before any assert: pytest's rewritten ones leave None in hidden variables
    assert filled == 4
    if sys.version_info < (3, 12):  # None is immortal from 3.12 on
        assert after == before - 4
    assert all(type(point) is Point for point in objects) and objects[3].x == 3.0
    first = objects[0]
    alone = object()
    one = sys.getrefcount(alone)  # of an object that only a local variable names: 2, or 1 where CPython borrows it (3.14)
    assert sys.getrefcount(first) == one + 1  # `first` and the array
    pydemo.fill_points(objects)  # the old Points are released
    assert sys.getrefcount(first) == one and objects[0] is not first
    nulls = np.empty(2, dtype=object)
    ctypes.memset(nulls.ctypes.data, 0, nulls.nbytes)
    assert pydemo.fill_points(nulls) == 2 and nulls[1].y == 1.0
    readonly = np.empty(2, dtype=object)
    readonly.flags.writeable = False
    with pytest.raises(ValueError):
        pydemo.fill_points(readonly)


def test_numpy_export_released_on_error():
    np = numpy()
    values = np.zeros(4, dtype="i8")
    count = sys.getrefcount(values)
    for call in (pydemo.mean, pydemo.count_true, pydemo.kinds, pydemo.fill_halves):
        with pytest.raises(TypeError):
            call(values)
    assert sys.getrefcount(values) == count
    values.resize(8, refcheck=True)  # refused while an export holds a reference


def test_raw_buffer_with_numpy():
    np = numpy()
    complex_values = np.zeros(3, dtype=np.complex128)
    info = pydemo.raw_info(complex_values, False)
    assert info == ((b"Zd", 16, "other"), ([3], False), (48, True))
    with pytest.raises(TypeError, match="cannot sum dtype other"):
        pydemo.total(complex_values)
    with pytest.raises(TypeError, match="cannot sum dtype object"):
        pydemo.total(np.empty(2, dtype=object))
    with pytest.raises(ValueError, match="not C-contiguous"):
        pydemo.raw_info(np.zeros((4, 4))[:, ::2], False)
    grid = np.arange(16.0).reshape(4, 4)
    strided = grid[:, ::2]
    info, strides, total = pydemo.raw_strided(strided)
    assert info == ((b"d", 8, "float64"), ([4, 2], False), (64, False))
    assert strides == [32, 16] and total == strided.sum()
    reverse = np.arange(5.0)[::-1]
    assert pydemo.raw_strided(reverse)[1:] == ([-8], 10.0)
    assert pydemo.raw_strided(np.asfortranarray(grid))[2] == grid.sum()
    assert pydemo.raw_strided(np.zeros(3, dtype="i4"))[2] is None
    values = np.arange(3, dtype=np.int64)
    assert pydemo.double_in_place(values) == 3 and values.tolist() == [0, 2, 4]
