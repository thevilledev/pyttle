"""The error model: builtin classes by index, custom classes in ExcCells, errors through
callbacks, fetch/restore edge cases, causes, OS errors, warnings."""

import builtins
import os
import traceback
import warnings

import pytest

import pydemo

CHECKED = os.environ.get("PYTTLE_CHECKED", "") not in ("", "0")

# The order of Exc::ALL.
EXC_NAMES = [
    "BaseException", "Exception", "TypeError", "ValueError", "RuntimeError", "IndexError", "KeyError",
    "AttributeError", "OverflowError", "ZeroDivisionError", "NotImplementedError", "OSError", "MemoryError",
    "SystemError", "StopIteration", "BufferError", "ImportError", "UnicodeDecodeError", "ArithmeticError",
    "LookupError", "AssertionError", "FileNotFoundError", "PermissionError", "Warning", "UserWarning",
    "DeprecationWarning", "RuntimeWarning", "FutureWarning", "KeyboardInterrupt", "RecursionError",
    "FileExistsError", "IsADirectoryError", "EOFError",
]


def test_every_builtin_class_by_index():
    assert pydemo.exc_count() == len(EXC_NAMES)
    for index, name in enumerate(EXC_NAMES):
        expected = getattr(builtins, name)
        with pytest.raises(BaseException) as info:
            pydemo.raise_exc(index, "message %d" % index)
        assert type(info.value) is expected, (index, name, info.value)
        if name == "UnicodeDecodeError":  # built from (encoding, object, start, end, reason)
            assert info.value.reason == "message %d" % index and info.value.object == b""
        elif name != "KeyError":
            assert str(info.value) == "message %d" % index
    assert pydemo.raise_exc(len(EXC_NAMES), "none") is None


def test_custom_exception_class():
    error = pydemo.DemoError
    assert issubclass(error, ValueError)
    assert error.__name__ == "DemoError" and error.__module__ == "pydemo"
    assert error.__doc__ == "Raised by the demo."
    assert pydemo.demo_error_again() is error
    with pytest.raises(error, match="^demo failure$"):
        pydemo.fail(1)
    with pytest.raises(ValueError, match="^bad value$") as info:
        pydemo.fail(0)
    assert type(info.value) is ValueError
    assert pydemo.fail(2) is None


def test_dotted_custom_exception_with_custom_base():
    deep = pydemo.DeepError
    assert deep.__module__ == "pydemo.sub" and deep.__name__ == "DeepError"
    assert deep.__mro__[1] is pydemo.DemoError
    with pytest.raises(pydemo.DemoError, match="deep failure") as info:
        pydemo.fail(3)
    assert type(info.value) is deep


def test_uncreated_cell_is_a_system_error():
    with pytest.raises(SystemError, match="pyttle: exception class was not created"):
        pydemo.fail(5)


def test_adopted_class():
    class Adopted(LookupError):
        pass

    pydemo.adopt_error(Adopted)
    with pytest.raises(Adopted, match="adopted failure"):
        pydemo.fail(4)

    class Again(Exception):
        pass

    pydemo.adopt_error(Again)
    with pytest.raises(Again):
        pydemo.fail(4)


def test_reentrant_creation_keeps_the_first_class():
    inner = []

    class Base(Exception):
        def __init_subclass__(cls, **kwargs):
            super().__init_subclass__(**kwargs)
            if not inner:
                inner.append(None)
                inner[0] = pydemo.create_reentrant(Base)

    outer = pydemo.create_reentrant(Base)
    assert outer is inner[0] and outer.__name__ == "Reentrant" and issubclass(outer, Base)
    assert pydemo.create_reentrant(Exception) is outer


def test_exception_through_callback_keeps_traceback():
    def inner(value):
        return 1 / value

    with pytest.raises(ZeroDivisionError) as info:
        pydemo.apply(inner, 0)
    names = [frame.name for frame in traceback.extract_tb(info.value.__traceback__)]
    assert "inner" in names
    assert pydemo.apply(len, [1, 2, 3]) == 3
    # Nested: Python -> native -> Python -> native -> Python raising.
    with pytest.raises(KeyError):
        pydemo.apply(lambda value: pydemo.apply(lambda key: {}[key], value), "k")


def test_fetch_with_nothing_set():
    with pytest.raises(SystemError, match="^pyttle: no exception set$"):
        pydemo.fetch_empty()


@pytest.mark.skipif(not CHECKED, reason="CPython's specialized calls do not check results; checked mode does")
def test_value_with_pending_error():
    with pytest.raises(SystemError) as info:
        pydemo.pending_and_value()
    assert str(info.value) == "pyttle: result with an exception set"
    assert isinstance(info.value.__cause__, KeyError)
    assert pydemo.fail(2) is None  # nothing left pending


def test_with_cause():
    with pytest.raises(RuntimeError, match="^outer$") as info:
        pydemo.with_cause()
    assert type(info.value.__cause__) is KeyError and info.value.__cause__.args == ("inner",)


def test_from_instance():
    original = KeyError("k")
    with pytest.raises(KeyError) as info:
        pydemo.raise_instance(original)
    assert info.value is original

    class Custom(Exception):
        pass

    with pytest.raises(Custom):
        pydemo.raise_instance(Custom(1, 2))
    with pytest.raises(TypeError):
        pydemo.raise_instance(3)


def test_os_error_code():
    with pytest.raises(FileNotFoundError) as info:
        pydemo.os_error_code(2)
    assert info.value.errno == 2 and info.value.strerror == "no such thing"
    with pytest.raises(PermissionError):
        pydemo.os_error_code(13)
    with pytest.raises(OSError):
        pydemo.os_error_code(9999)


def test_io_error_of_a_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError) as info:
        pydemo.open_file(str(tmp_path / "missing"))
    assert info.value.errno == 2
    (tmp_path / "there").write_text("x")
    assert pydemo.open_file(str(tmp_path / "there")) is True


def test_message_matches_value():
    message, (is_value_error, matches) = pydemo.catch(lambda: pydemo.fail(1), pydemo.DemoError)
    assert (message, is_value_error, matches) == ("demo failure", True, True)
    message, (is_value_error, matches) = pydemo.catch(lambda: [][1], (KeyError, IndexError))
    assert is_value_error is False and matches is True and "index out of range" in message
    assert pydemo.catch(lambda: None, ValueError) == ("no error", (False, False))
    value = pydemo.catch_value(lambda: pydemo.fail(1))
    assert type(value) is pydemo.DemoError and value.args == ("demo failure",)


def test_nul_in_message():
    with pytest.raises(ValueError) as info:
        pydemo.raise_exc(3, "a\0b")
    assert str(info.value) == "a\0b"


def test_warning():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        pydemo.warn("careful")
    assert len(caught) == 1 and caught[0].category is UserWarning and str(caught[0].message) == "careful"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(UserWarning, match="careful"):
            pydemo.warn("careful")
