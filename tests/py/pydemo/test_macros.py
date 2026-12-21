"""What only the macros decide: trailing commas, zero parameters, `py: Python` first, middle
and last, defaults that are calls or name earlier parameters, docs with quotes and backslashes, parameters named
like the trampolines' locals, groups and classes of 40 items, two glue modules in one file, a method named like a
parameter of another method, slot methods taking `py: Python`; and the worked example, loaded as
the second module `pydemo_example` of the same shared object."""

import importlib.machinery
import importlib.util

import pytest

import pydemo
from pydemo import Gauge


def test_trailing_commas_and_zero_parameters():
    assert pydemo.trailing(2) == 6 and pydemo.trailing(2, 5) == 10 and pydemo.trailing(b=1, a=4) == 4
    assert pydemo.zero() == "zero"
    with pytest.raises(TypeError, match=r"zero\(\) takes at most 0 positional arguments \(1 given\)"):
        pydemo.zero(1)
    assert pydemo.also() is None and pydemo.also(3) == 3
    assert Gauge().value == 1.0 and Gauge(2.0).times() == 4.0 and Gauge.unit().value == 1.0


def test_token_parameters_anywhere():
    assert pydemo.py_alone() is True
    with pytest.raises(TypeError, match="takes at most 0 positional arguments"):
        pydemo.py_alone(None)
    assert pydemo.two_tokens(5) == 5 and pydemo.two_tokens(a=6) == 6
    with pytest.raises(TypeError, match="unexpected keyword argument 'py2'"):
        pydemo.two_tokens(1, py2=2)
    assert pydemo.py_first(5) == 4 and pydemo.py_middle(5, 2) == 3 and pydemo.py_last(5, b=0) == 5
    assert Gauge(3.0).times(factor=1.0) == 3.0


def test_defaults_that_are_calls_or_name_earlier_parameters():
    first, second = pydemo.call_default(), pydemo.call_default()
    assert first == ([1, 2, 3], "dflt") and first[0] is not second[0]  # evaluated per call
    assert pydemo.call_default([9], label="x") == ([9], "x")
    assert pydemo.earlier(3) == (3, 6, 9)
    assert pydemo.earlier(3, 1) == (3, 1, 4)
    assert pydemo.earlier(3, c=0) == (3, 6, 0)
    assert pydemo.earlier(a=-2) == (-2, -4, -6)


def test_docs_with_quotes_and_backslashes():
    assert pydemo.quoted.__doc__ == (
        "Quotes \"double\" and 'single', a backslash \\ and \\n kept as text.\n\n"
        "A second paragraph with a tab\\there and a closing quote\"."
    )
    assert pydemo.call_default.__doc__ == "Defaults that are calls (a macro, a path call)."
    assert pydemo.zero.__doc__ is None or pydemo.zero.__doc__ == ""
    assert Gauge.__doc__ == "Slot methods with `py: Python`, and methods whose parameters are named like other methods."
    assert Gauge.value.__doc__ == "The value." and Gauge.scaled.__doc__ == "`value` is also the getter's name."


def test_parameters_named_like_trampoline_locals():
    assert pydemo.hygiene(1, 2, 3, 4, 5, 6, 7, 8) == 36
    assert pydemo.hygiene(module=1, specs=1, slots=1, result=1, error=1, args=1, nargs=1, glue=1) == 8
    assert pydemo.value(4) == -4 and pydemo.value(value=-1) == 1


def test_forty_functions_in_one_group():
    names = ["f%02d" % i for i in range(40)]
    assert all(callable(getattr(pydemo, name)) for name in names)
    assert [getattr(pydemo, name)() for name in names] == list(range(40))
    assert pydemo.f17(x=-1) == -1 and pydemo.f39.__name__ == "f39"


def test_forty_methods_in_one_class():
    wide = pydemo.wide(100)
    assert type(wide).__name__ == "Wide" and type(wide).__module__ == "pydemo"
    assert [getattr(wide, "m%02d" % i)() for i in range(40)] == [100 + i for i in range(40)]
    assert pydemo.wide(2**63 - 1).m01() == -(2**63)  # wraps, as the method says, instead of aborting
    with pytest.raises(TypeError, match="cannot create 'pydemo.Wide' instances"):
        pydemo.Wide()


def test_methods_and_parameters_sharing_names():
    gauge = Gauge(2.0)
    assert gauge.value == 2.0  # the getter `value`
    assert gauge.scaled(3.0) == 6.0 and gauge.scaled(value=0.5) == 1.0  # a parameter named `value`
    assert gauge.offset() == 2.5 and gauge.offset(scaled=1.0) == 3.0  # a parameter named like a method
    with pytest.raises(AttributeError):
        gauge.value = 1.0


def test_slot_methods_taking_the_token():
    gauge = Gauge(2.5)
    assert repr(gauge) == "Gauge(2.5)" and str(gauge) == "2.5 units"
    assert gauge.label == "gauge 2.5"
    assert hash(gauge) == hash(Gauge(2.5)) and {gauge: 1}[Gauge(2.5)] == 1
    assert gauge == Gauge(2.5) and Gauge(1.0) < gauge and not (gauge < Gauge(1.0))
    assert (gauge == 2.5) is False  # NotImplemented on both sides: identity
    with pytest.raises(TypeError):
        gauge <= Gauge(3.0)  # Le is NotImplemented

    class Sub(Gauge):
        pass

    assert repr(Sub(1.0)) == "Gauge(1.0)" and Sub(1.0) == Gauge(1.0)


def load_example():
    loader = importlib.machinery.ExtensionFileLoader("pydemo_example", pydemo.__file__)
    spec = importlib.util.spec_from_file_location("pydemo_example", pydemo.__file__, loader=loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_worked_example_functions():
    example = load_example()
    assert example.__name__ == "pydemo_example" and example.__doc__ == "The pyttle demo module."
    assert example.ANSWER == 42
    assert (example.scale(2.0), example.scale(2, factor=0.5)) == (4.0, 1.0)
    with pytest.raises(TypeError) as error:
        example.scale()
    assert str(error.value) == "scale() missing required argument 'value'"
    with pytest.raises(TypeError) as error:
        example.scale(1, 2, 3)
    assert str(error.value) == "scale() takes at most 2 positional arguments (3 given)"
    assert example.scale.__doc__ == "Scales `value`, by 2 unless told otherwise."
    assert issubclass(example.DemoError, ValueError) and example.DemoError.__doc__ == "Raised by the demo."
    assert example.mean(memoryview(bytearray(16)).cast("d")) == 0.0


def test_worked_example_with_numpy():
    np = pytest.importorskip("numpy")
    example = load_example()
    assert example.mean(np.arange(6.0).reshape(2, 3)) == 2.5
    with pytest.raises(TypeError, match='argument \'values\': buffer has format "l" and item size 8'):
        example.mean(np.array([1, 2]))
    with pytest.raises(example.DemoError, match="mean of an empty buffer"):
        example.mean(np.array([]))


def test_worked_example_class():
    example = load_example()
    point = example.Point(3.0, y=4.0)
    assert (repr(point), point.x, len(point)) == ("Point(3.0, 4.0)", 3.0, 2)
    assert type(point).__module__ == "pydemo_example" and type(point) is not pydemo.Point
    assert point.distance(example.Point.origin()) == 5.0
    assert point == example.Point(3, 4) and hash(point) == hash(example.Point(3, 4))
    assert point != example.Point(3, 5)
    with pytest.raises(ValueError, match="NaN coordinate"):
        example.Point(float("nan"))
    with pytest.raises(TypeError):
        point.distance(pydemo.Point(0, 0))  # another module's class

    class Sub(example.Point):
        __slots__ = ()

    assert (type(Sub(1.0, 2.0)).__name__, Sub(1.0).moved(dx=1).x) == ("Sub", 2.0)
    import weakref

    assert weakref.ref(point)() is point
    assert example.Point.x.__doc__ == "The first coordinate."
