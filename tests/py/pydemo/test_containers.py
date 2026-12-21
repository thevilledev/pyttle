"""Containers: Option, Vec, tuples, Vec<u8> as bytes, nesting, the sequence rules (str,
generators and sets rejected), large lists, class instances taken as Vec<PyObject>, and dicts through PyDict."""

import array
import sys

import pytest

import pydemo
from pydemo import Point


def test_vec_round_trips():
    assert pydemo.id_vec_i64([]) == [] and type(pydemo.id_vec_i64(())) is list
    assert pydemo.id_vec_i64((1, 2, 3)) == [1, 2, 3]
    assert pydemo.id_vec_i64(range(5)) == [0, 1, 2, 3, 4]
    assert pydemo.id_vec_f64([1, 2.5]) == [1.0, 2.5]
    assert pydemo.id_vec_bool([True, False]) == [True, False]
    assert pydemo.id_vec_str(["a", "", "日本"]) == ["a", "", "日本"]
    assert pydemo.id_vec_i64(array.array("q", [4, 5])) == [4, 5]


def test_vec_u8_is_bytes_and_vec_of_bytes_is_a_list():
    assert pydemo.id_vec_u8(b"ab") == b"ab"
    assert pydemo.id_vec_bytes([b"a", bytearray(b"bc"), b""]) == [b"a", b"bc", b""]
    assert all(type(item) is bytes for item in pydemo.id_vec_bytes([bytearray(b"x")]))
    assert pydemo.byte_values(bytearray(b"\x01\x02")) == [1, 2]


def test_options_and_nesting():
    assert pydemo.id_vec_opt([1, None, 3]) == [1, None, 3]
    assert pydemo.id_opt_vec(None) is None and pydemo.id_opt_vec((1, 2)) == [1, 2]
    assert pydemo.id_nested([[1], [], (2, 3)]) == [[1], [], [2, 3]]
    assert pydemo.id_pairs([(1, 2), [3.5, 4]]) == [(1.0, 2.0), (3.5, 4.0)]
    assert type(pydemo.id_pairs([(1, 2)])[0]) is tuple


def test_tuples_of_every_arity():
    assert pydemo.id_pair((1, "a")) == (1, "a") and pydemo.id_pair([1, "a"]) == (1, "a")
    assert pydemo.id_triple((1, "b", 2)) == (1, "b", 2.0)
    assert pydemo.id_quad((True, 1, None, b"z")) == (True, 1, None, b"z")
    assert pydemo.id_quad([False, 2, 1.5, bytearray(b"")]) == (False, 2, 1.5, b"")
    for bad in ((1,), (1, "a", 3), [], "ab"):
        with pytest.raises(TypeError):
            pydemo.id_pair(bad)
    with pytest.raises(TypeError, match="expected a sequence of length 3, got length 2"):
        pydemo.id_triple((1, "b"))


def test_sequence_rejections():
    with pytest.raises(TypeError, match="expected a sequence, got str"):
        pydemo.id_vec_i64("123")
    with pytest.raises(TypeError, match="expected a sequence, got str"):
        pydemo.id_vec_str("abc")
    for bad in ((i for i in range(3)), {1, 2}, frozenset(), {1: 2}.keys(), iter([1]), 5, None):
        with pytest.raises(TypeError):
            pydemo.id_vec_i64(bad)


def test_item_errors_name_the_index():
    with pytest.raises(TypeError, match="item 2: "):
        pydemo.id_vec_i64([1, 2, "x"])
    with pytest.raises(TypeError, match="item 1: "):
        pydemo.id_nested([[1], [2, None]])
    with pytest.raises(OverflowError):
        pydemo.id_vec_i64([1, 2**64])


def test_large_lists():
    values = [float(i) for i in range(1_000_000)]
    assert pydemo.sum_f64(values) == sum(values)
    assert pydemo.sum_i64(range(1_000_000)) == 499999500000
    result = pydemo.id_vec_i64(list(range(1_000_000)))
    assert len(result) == 1_000_000 and result[-1] == 999_999


def test_instances_as_vec_of_objects():
    points = [Point(1, 2), Point(3, 4), Point(-1, 0.5)]
    before = [sys.getrefcount(point) for point in points]
    assert pydemo.points_sum(points) == (3.0, 6.5)
    assert pydemo.points_sum([]) == (0.0, 0.0)
    assert [sys.getrefcount(point) for point in points] == before
    with pytest.raises(TypeError):
        pydemo.points_sum([Point(1, 2), "nope"])
    objects = [object(), None, 1]
    result = pydemo.id_objects(objects)
    assert result == objects and all(a is b for a, b in zip(result, objects))


def test_items_built_by_getitem_are_owned():
    class Fresh:
        """A sequence whose items are new objects each time: a borrow of an item would dangle."""

        def __len__(self):
            return 3

        def __getitem__(self, index):
            if index >= 3:
                raise IndexError(index)
            return "item-%d" % index * 50

    assert pydemo.id_vec_str(Fresh()) == ["item-%d" % i * 50 for i in range(3)]


def test_dicts():
    assert pydemo.dict_doubled({"a": 1, "b": -2}) == {"a": 2, "b": -4}
    assert pydemo.dict_doubled({}) == {}
    assert pydemo.dict_keys({"b": 1, "a": None}) == ["a", "b"]
    marker = object()
    built = pydemo.dict_of([("x", marker), ("y", 1)])
    assert type(built) is dict and built["x"] is marker and built["y"] == 1
    assert pydemo.dict_of([("k", 1), ("k", 2)]) == {"k": 2}  # duplicate keys keep the last
    with pytest.raises(TypeError):
        pydemo.dict_doubled({1: 2})
    with pytest.raises(TypeError):
        pydemo.dict_doubled({"a": "b"})
    with pytest.raises(TypeError, match="expected dict"):
        pydemo.dict_doubled([("a", 1)])
