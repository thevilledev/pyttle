"""Scalars and text: every row of the conversion table in both directions, the boundaries of
each integer type, bool strictness, float specials, and the corners of str and bytes. numpy rows skip where
numpy is missing (the older interpreters)."""

import math
import struct

import pytest

import pydemo

I64 = (-(2**63), 2**63 - 1)
INTEGERS = [
    (pydemo.id_i64, -(2**63), 2**63 - 1),
    (pydemo.id_i32, -(2**31), 2**31 - 1),
    (pydemo.id_isize, -(2**63), 2**63 - 1),
    (pydemo.id_u32, 0, 2**32 - 1),
    (pydemo.id_u64, 0, 2**64 - 1),
    (pydemo.id_usize, 0, 2**64 - 1),
]


@pytest.mark.parametrize("function, low, high", INTEGERS, ids=lambda it: getattr(it, "__name__", str(it)))
def test_integer_boundaries(function, low, high):
    for value in (low, high, 0, 1, low + 1, high - 1):
        result = function(value)
        assert result == value and type(result) is int
    with pytest.raises(OverflowError):
        function(high + 1)
    with pytest.raises(OverflowError):
        function(low - 1)


def test_unsigned_negative_is_overflow():
    for function in (pydemo.id_u32, pydemo.id_u64, pydemo.id_usize):
        with pytest.raises(OverflowError, match="negative"):
            function(-1)


def test_integers_take_index_not_float_or_str():
    class Index:
        def __index__(self):
            return 7

    assert pydemo.id_i64(Index()) == 7 and pydemo.id_u32(Index()) == 7
    assert pydemo.id_i64(True) == 1  # bool is an int subclass with __index__
    for bad in (1.5, 2.0, "1", b"1", None, [1]):
        with pytest.raises(TypeError):
            pydemo.id_i64(bad)
        with pytest.raises(TypeError):
            pydemo.id_u64(bad)


def test_int_subclass_round_trip_is_plain_int():
    class Big(int):
        pass

    result = pydemo.id_i64(Big(5))
    assert result == 5 and type(result) is int


def test_bool_is_strict():
    assert pydemo.id_bool(True) is True and pydemo.id_bool(False) is False
    for bad in (1, 0, None, "True", 1.0, []):
        with pytest.raises(TypeError, match="expected bool"):
            pydemo.id_bool(bad)


def test_float_accepts_int_float_and_dunders():
    class Floaty:
        def __float__(self):
            return 2.5

    class Index:
        def __index__(self):
            return 3

    assert pydemo.id_f64(1.25) == 1.25 and pydemo.id_f64(3) == 3.0 and type(pydemo.id_f64(3)) is float
    assert pydemo.id_f64(Floaty()) == 2.5 and pydemo.id_f64(Index()) == 3.0
    assert pydemo.id_f64(2**53) == float(2**53)
    for bad in ("1.0", None, b"1", [1.0]):
        with pytest.raises(TypeError):
            pydemo.id_f64(bad)
    with pytest.raises(OverflowError):
        pydemo.id_f64(10**400)
    assert pydemo.id_f64(-1.0) == -1.0  # the error marker value without an error set


def test_float_specials_round_trip():
    assert math.isnan(pydemo.id_f64(float("nan")))
    assert pydemo.id_f64(float("inf")) == math.inf and pydemo.id_f64(-math.inf) == -math.inf
    negative_zero = pydemo.id_f64(-0.0)
    assert negative_zero == 0.0 and math.copysign(1.0, negative_zero) == -1.0
    assert pydemo.f64_bits(-0.0) == 1 << 63
    payload = struct.unpack("<d", struct.pack("<Q", 0x7FF8000000000123))[0]
    assert pydemo.f64_bits(payload) == 0x7FF8000000000123
    assert pydemo.id_f64(5e-324) == 5e-324 and pydemo.id_f64(1.7976931348623157e308) == 1.7976931348623157e308


def test_str_round_trip():
    for text in ("", "a", "héllo", "日本語", "\U0001f600", "a\0b", "\0", "x" * 100_000):
        assert pydemo.id_str(text) == text and pydemo.id_string(text) == text
    assert pydemo.str_sizes("é\U0001f600") == (6, 2)
    assert pydemo.utf8("é") == "é".encode() and pydemo.utf8("a\0") == b"a\0"


def test_str_subclass_and_rejections():
    class Text(str):
        pass

    result = pydemo.id_string(Text("abc"))
    assert result == "abc" and type(result) is str
    for bad in (b"abc", bytearray(b"a"), 1, None, ["a"]):
        with pytest.raises(TypeError):
            pydemo.id_str(bad)


def test_lone_surrogates_raise_unicode_encode_error():
    for text in ("\ud800", "a\udfffb", "\udc80"):
        with pytest.raises(UnicodeEncodeError):
            pydemo.id_str(text)
        with pytest.raises(UnicodeEncodeError):
            pydemo.id_string(text)


def test_bytes_rows():
    for data in (b"", b"\0", b"abc", bytes(range(256)), b"x" * 100_000):
        assert pydemo.id_bytes(data) == data and type(pydemo.id_bytes(data)) is bytes
        assert pydemo.id_vec_u8(data) == data and type(pydemo.id_vec_u8(data)) is bytes
        assert pydemo.id_vec_u8(bytearray(data)) == data
    assert pydemo.byte_values(b"\x00\xff") == [0, 255]
    for bad in (bytearray(b"a"), memoryview(b"a"), "a", [1]):
        with pytest.raises(TypeError, match="expected bytes"):
            pydemo.id_bytes(bad)
    for bad in (memoryview(b"a"), "a", [1, 2], None):
        with pytest.raises(TypeError, match="expected bytes or bytearray"):
            pydemo.id_vec_u8(bad)


def test_unit_objects_and_option():
    assert pydemo.unit() is None
    marker = object()
    assert pydemo.id_object(marker) is marker and pydemo.id_ref(marker) is marker
    assert pydemo.id_opt_i64(None) is None and pydemo.id_opt_i64(5) == 5
    assert pydemo.id_opt_str(None) is None and pydemo.id_opt_str("x") == "x"
    with pytest.raises(TypeError):
        pydemo.id_opt_i64("x")
    items = (1, 2)
    assert pydemo.id_tuple(items) is items and pydemo.id_list([1]) == [1]
    with pytest.raises(TypeError, match="expected tuple"):
        pydemo.id_tuple([1])


def test_numpy_scalars():
    np = pytest.importorskip("numpy")
    for kind in (np.int8, np.int16, np.int32, np.int64, np.uint8, np.uint64, np.intp):
        assert pydemo.id_i64(kind(5)) == 5 and type(pydemo.id_i64(kind(5))) is int
    assert pydemo.id_u64(np.uint64(2**64 - 1)) == 2**64 - 1
    with pytest.raises(OverflowError):
        pydemo.id_u32(np.int64(-1))
    for kind in (np.float16, np.float32, np.float64):
        assert pydemo.id_f64(kind(1.5)) == 1.5
    with pytest.raises(TypeError):
        pydemo.id_i64(np.float64(1.0))
    for flag in (np.True_, np.False_):
        with pytest.raises(TypeError):
            pydemo.id_bool(flag)  # rejected on purpose; the overlay converts
    assert pydemo.id_str(np.str_("abc")) == "abc"  # numpy's str_ is a str subclass
