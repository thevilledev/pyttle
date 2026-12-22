"""Argument binding: positional, keyword, default, missing, extra and duplicate arguments,
the four TypeError texts as golden strings, and hypothesis twins: for each function a pure-Python function with
the same signature, called with random args/kwargs, must give the same value or the same exception class
(not the same message: CPython's texts for Python functions differ)."""

import gc

import pytest

import pydemo

GOLDEN = [
    (lambda: pydemo.add(1, 2, 3), "add() takes at most 2 positional arguments (3 given)"),
    (lambda: pydemo.no_args(1), "no_args() takes at most 0 positional arguments (1 given)"),
    (lambda: pydemo.add(1, b=2, c=3), "add() got an unexpected keyword argument 'c'"),
    (lambda: pydemo.no_args(x=1), "no_args() got an unexpected keyword argument 'x'"),
    (lambda: pydemo.add(1, 2, a=3), "add() got multiple values for argument 'a'"),
    (lambda: pydemo.defaults(1, 2, b=3), "defaults() got multiple values for argument 'b'"),
    (lambda: pydemo.add(1), "add() missing required argument 'b'"),
    (lambda: pydemo.add(b=1), "add() missing required argument 'a'"),
    (lambda: pydemo.six(1, 2, d=3), "six() missing required argument 'c'"),
    (lambda: pydemo.py_middle(), "py_middle() missing required argument 'a'"),
    (lambda: pydemo.py_last(1, 2, 3), "py_last() takes at most 2 positional arguments (3 given)"),
    (lambda: pydemo.py_first(1, py=2), "py_first() got an unexpected keyword argument 'py'"),
]


@pytest.mark.parametrize("call, message", GOLDEN, ids=[message for _, message in GOLDEN])
def test_golden_type_errors(call, message):
    with pytest.raises(TypeError) as error:
        call()
    assert str(error.value) == message


def test_positional_keyword_and_defaults():
    assert pydemo.add(1, 2) == 3 and pydemo.add(a=1, b=2) == 3 and pydemo.add(1, b=2) == 3
    assert pydemo.add(b=2, a=1) == 3
    assert pydemo.defaults(1) == (1, 2, "c")
    assert pydemo.defaults(1, c="z") == (1, 2, "z") and pydemo.defaults(1, 5, "y") == (1, 5, "y")
    assert pydemo.defaults(c="q", a=0) == (0, 2, "q")
    assert pydemo.six(1, 2, 3) == [1, 2, 3, 4, 5, 6] and pydemo.six(1, 2, 3, f=9) == [1, 2, 3, 4, 5, 9]
    assert pydemo.six(*range(6)) == list(range(6)) and pydemo.six(**dict(zip("abcdef", range(6)))) == list(range(6))
    assert pydemo.opt_kw() is None and pydemo.opt_kw(3) == 3 and pydemo.opt_kw(value=None) is None
    assert pydemo.no_args() == 42 and pydemo.no_args(**{}) == 42


def test_token_parameter_takes_no_argument():
    assert pydemo.py_first(5) == 4 and pydemo.py_first(5, 2) == 3 and pydemo.py_first(a=5, b=3) == 2
    assert pydemo.py_middle(5) == 4 and pydemo.py_middle(5, 2) == 3 and pydemo.py_middle(b=1, a=1) == 0
    assert pydemo.py_last(5) == 4 and pydemo.py_last(5, 2) == 3 and pydemo.py_last(5, b=0) == 5


def test_conversion_errors_name_the_argument():
    # pyttle's own TypeErrors get the prefix; one CPython raised (PyNumber_Index) keeps its text
    with pytest.raises(TypeError, match="^'str' object cannot be interpreted as an integer$"):
        pydemo.add("x", 1)
    with pytest.raises(TypeError, match="argument 'name'"):
        pydemo.mixed(1, 2)
    with pytest.raises(TypeError, match="argument 'c'"):
        pydemo.defaults(1, c=3)
    with pytest.raises(TypeError, match="argument 'value'"):
        pydemo.id_bool(1)


def test_keywords_that_are_not_str_and_odd_mappings():
    with pytest.raises(TypeError):
        pydemo.add(1, **{"b": 2, "a": 1})
    assert pydemo.add(*[1], **{"b": 2}) == 3

    class Key(str):
        pass

    assert pydemo.add(1, **{Key("b"): 2}) == 3


def test_bound_methods_and_functools():
    import functools

    assert functools.partial(pydemo.add, 1)(2) == 3
    assert functools.partial(pydemo.defaults, c="p")(1) == (1, 2, "p")
    assert list(map(pydemo.add, [1, 2], [3, 4])) == [4, 6]


# Hypothesis twins -----------------------------------------------------------------------------------------------

I64_MIN, I64_MAX = -(2**63), 2**63 - 1


def wrap(value):
    return (value - I64_MIN) % 2**64 + I64_MIN


def as_int(value, low, high):
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, bool):
            value = int(value)
        else:
            raise TypeError("not an int")
    if not low <= value <= high:
        raise OverflowError("out of range")
    return value


def as_i64(value):
    return as_int(value, I64_MIN, I64_MAX)


def as_float(value):
    if isinstance(value, (str, bytes, type(None), list, tuple, dict)):
        raise TypeError("not a float")
    return float(value)


def as_str(value):
    if not isinstance(value, str):
        raise TypeError("not a str")
    value.encode()  # lone surrogates
    return value


def as_bool(value):
    if value is not True and value is not False:
        raise TypeError("not a bool")
    return value


def twin_add(a, b):
    return wrap(as_i64(a) + as_i64(b))


def twin_scale(value, factor=2.0):
    return as_float(value) * as_float(factor)


def twin_defaults(a, b=2, c="c"):
    return (as_i64(a), as_i64(b), as_str(c))


def twin_py(a, b=1):
    return wrap(as_i64(a) - as_i64(b))


def twin_mixed(name, count, ratio=0.5, flag=False):
    return (as_str(name), as_int(count, 0, 2**64 - 1), as_float(ratio), as_bool(flag))


def twin_six(a, b, c, d=4, e=5, f=6):
    return [as_i64(x) for x in (a, b, c, d, e, f)]


def twin_opt_kw(value=None):
    return None if value is None else as_i64(value)


def twin_char_at(text, n):
    text, n = as_str(text), as_int(n, 0, 2**64 - 1)
    if n >= len(text):
        raise IndexError(n)
    return text[n]


def twin_no_args():
    return 42


TWINS = [
    (pydemo.add, twin_add, ["a", "b"]),
    (pydemo.scale, twin_scale, ["value", "factor"]),
    (pydemo.defaults, twin_defaults, ["a", "b", "c"]),
    (pydemo.py_first, twin_py, ["a", "b"]),
    (pydemo.py_middle, twin_py, ["a", "b"]),
    (pydemo.py_last, twin_py, ["a", "b"]),
    (pydemo.mixed, twin_mixed, ["name", "count", "ratio", "flag"]),
    (pydemo.six, twin_six, list("abcdef")),
    (pydemo.opt_kw, twin_opt_kw, ["value"]),
    (pydemo.char_at, twin_char_at, ["text", "n"]),
    (pydemo.no_args, twin_no_args, []),
]


def outcome(function, args, kwargs):
    try:
        return ("value", function(*args, **kwargs))
    except Exception as error:  # the class only; the binder's messages differ from CPython's
        kind = type(error)
        return ("error", TypeError if kind is TypeError else OverflowError if issubclass(kind, OverflowError) else kind)


def same(left, right):
    if left[0] == "value" and right[0] == "value":
        return repr(left[1]) == repr(right[1])  # NaN equals NaN, -0.0 differs from 0.0
    return left == right


@pytest.mark.parametrize("native, twin, names", TWINS, ids=[native.__name__ for native, _, _ in TWINS])
def test_twins(native, twin, names):
    hypothesis = pytest.importorskip("hypothesis")
    st = hypothesis.strategies
    values = st.one_of(
        st.integers(min_value=-(2**65), max_value=2**65),
        st.integers(min_value=-5, max_value=5),
        st.floats(allow_nan=True, allow_infinity=True),
        st.text(max_size=5),
        st.booleans(),
        st.none(),
        st.binary(max_size=3),
    )
    keywords = st.dictionaries(st.sampled_from(names + ["zz", "py"]), values, max_size=len(names) + 1)

    @hypothesis.settings(max_examples=2000, deadline=None, database=None,
                         suppress_health_check=list(hypothesis.HealthCheck))
    @hypothesis.given(st.lists(values, max_size=len(names) + 1), keywords)
    def check(args, kwargs):
        expected, actual = outcome(twin, args, kwargs), outcome(native, args, kwargs)
        assert same(expected, actual), (args, kwargs, expected, actual)

    check()


def test_keyword_values_outlive_the_dict_they_came_in():
    """A conversion that runs Python code may empty the dict that the constructor was called with."""
    class Second:
        def __float__(self):
            return 2.0

    class First:
        def __float__(self):
            keywords.clear()
            gc.collect()
            return 1.0

    for _ in range(50):
        keywords = {"x": First(), "y": Second()}
        point = pydemo.call_kw(pydemo.Point, (), keywords)
        assert (point.x, point.y) == (1.0, 2.0) and not keywords
