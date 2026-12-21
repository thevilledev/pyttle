"""Hostile arguments: dunders that
raise, return the wrong type or mutate the arguments during extraction, lengths that cannot be allocated, and
buffer exporters written in Python. Each case must end in a Python exception, never an abort."""

import sys

import pytest

import pydemo


class Boom(Exception):
    pass


def test_index_that_raises_or_lies():
    class Raises:
        def __index__(self):
            raise Boom("index")

    class WrongType:
        def __index__(self):
            return 1.5

    class Huge:
        def __index__(self):
            return 2**100

    with pytest.raises(Boom):
        pydemo.id_i64(Raises())
    with pytest.raises(TypeError):
        pydemo.id_i64(WrongType())
    with pytest.raises(OverflowError):
        pydemo.id_u32(Huge())
    with pytest.raises(Boom):
        pydemo.id_vec_i64([1, Raises()])


def test_float_that_raises_or_lies():
    class Raises:
        def __float__(self):
            raise Boom("float")

    class WrongType:
        def __float__(self):
            return "1.0"

    class MinusOne:
        def __float__(self):
            return -1.0

    with pytest.raises(Boom):
        pydemo.id_f64(Raises())
    with pytest.raises(TypeError):
        pydemo.id_f64(WrongType())
    assert pydemo.id_f64(MinusOne()) == -1.0


def test_len_and_getitem_that_raise_or_lie():
    class LenRaises:
        def __len__(self):
            raise Boom("len")

        def __getitem__(self, index):
            return 1

    class LenWrong:
        def __len__(self):
            return "3"

        def __getitem__(self, index):
            return 1

    class Shrinks:
        def __len__(self):
            return 5

        def __getitem__(self, index):
            if index >= 2:
                raise IndexError(index)
            return index

    class ItemRaises:
        def __len__(self):
            return 2

        def __getitem__(self, index):
            raise Boom("item")

    with pytest.raises(Boom):
        pydemo.id_vec_i64(LenRaises())
    with pytest.raises(TypeError):
        pydemo.id_vec_i64(LenWrong())
    with pytest.raises(IndexError):
        pydemo.id_vec_i64(Shrinks())
    with pytest.raises(Boom):
        pydemo.id_vec_i64(ItemRaises())
    with pytest.raises(Boom):
        pydemo.id_pair(ItemRaises())


def test_lengths_that_cannot_be_allocated():
    class Huge:
        def __init__(self, length):
            self.length = length

        def __len__(self):
            return self.length

        def __getitem__(self, index):
            return 1

    for length in (2**62, 2**63 - 1, 2**40):
        with pytest.raises((MemoryError, OverflowError)):
            pydemo.id_vec_i64(Huge(length))
    with pytest.raises((MemoryError, OverflowError)):
        pydemo.id_vec_bytes(Huge(2**61))
    with pytest.raises(OverflowError):
        pydemo.id_vec_i64(Huge(2**64))


def test_items_that_mutate_the_sequence_during_extraction():
    values = [1, 2, 3, 4]

    class Clears:
        def __index__(self):
            values.clear()
            return 0

    values[1] = Clears()
    with pytest.raises(IndexError):
        pydemo.id_vec_i64(values)  # the length snapshot is 4, the list is empty after item 1

    grows = [1]

    class Appends:
        def __index__(self):
            grows.append(Appends())
            return 7

    grows.append(Appends())
    assert pydemo.id_vec_i64(grows) == [1, 7]  # items appended after the snapshot are not read


def test_arguments_mutated_while_others_are_extracted():
    shared = ["text"]

    class Mutates:
        def __index__(self):
            shared[0] = None
            del shared[:]
            return 3

    assert pydemo.mixed(shared[0], Mutates()) == ("text", 3, 0.5, False)

    keywords = {}

    class AddsKeyword:
        def __index__(self):
            keywords["c"] = "late"
            return 1

    keywords["a"] = AddsKeyword()
    assert pydemo.defaults(**keywords) == (1, 2, "c")


def test_eq_and_hash_raising_on_keywords():
    class Key(str):
        def __eq__(self, other):
            raise Boom("eq")

        __hash__ = str.__hash__

    # the binder compares keyword names by content; a str subclass with a raising __eq__ must not crash it
    try:
        result = pydemo.add(1, **{Key("b"): 2})
    except (Boom, TypeError):
        pass
    else:
        assert result == 3


def test_reentrant_dunders_call_back_into_the_extension():
    class Reenters:
        def __index__(self):
            return pydemo.add(pydemo.id_i64(2), 3)

    assert pydemo.add(Reenters(), Reenters()) == 10


@pytest.mark.skipif(sys.version_info < (3, 12), reason="__buffer__ in Python is 3.12+")
def test_python_buffer_exporters():
    class Raises:
        def __buffer__(self, flags):
            raise Boom("buffer")

    class NotABuffer:
        def __buffer__(self, flags):
            return 5

    class Good:
        def __init__(self):
            self.data = bytearray(16)

        def __buffer__(self, flags):
            return memoryview(self.data)

    for function in (pydemo.mean, lambda it: pydemo.accepts("uint8", it), lambda it: pydemo.raw_info(it, False)):
        with pytest.raises(Boom):
            function(Raises())
        with pytest.raises(TypeError):
            function(NotABuffer())
    assert pydemo.accepts("uint8", Good())[0] == 16
    assert pydemo.raw_info(Good(), True)[0] == (b"B", 1, "uint8")


def test_str_and_bytes_that_change_type():
    class Text(str):
        def __str__(self):
            raise Boom("str")

    assert pydemo.id_string(Text("ok")) == "ok"  # the value is read directly, __str__ is never called

    class Data(bytes):
        def __bytes__(self):
            raise Boom("bytes")

    assert pydemo.id_bytes(Data(b"ok")) == b"ok"


def test_sizes_from_arguments_never_abort():
    # results sized by an argument are reserved fallibly: MemoryError, not an abort of the interpreter
    for call in (lambda: pydemo.ramp_bytes(2**61), lambda: pydemo.ramp(2**31, 2**31), lambda: pydemo.ramp(2**40, 1)):
        with pytest.raises(MemoryError):
            call()
    with pytest.raises(ValueError):
        pydemo.ramp_bytes(-1)
    with pytest.raises(ValueError):
        pydemo.ramp(2**62, 4)
    assert len(pydemo.ramp_bytes(3)) == 24
