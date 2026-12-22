"""Native classes. Also runs without pytest (`python test_class.py`), so that the
interpreters without pytest check the same .so."""

import re
import sys

try:
    from pytest import raises
except ImportError:  # the standalone runner below

    class raises:
        def __init__(self, kind, match=None):
            self.kind, self.match, self.value = kind, match, None

        def __enter__(self):
            return self

        def __exit__(self, kind, value, tb):
            if kind is None:
                raise AssertionError("no %s raised" % self.kind.__name__)
            if not issubclass(kind, self.kind):
                return False
            if self.match is not None and not re.search(self.match, str(value)):
                raise AssertionError("%r does not match %r" % (str(value), self.match))
            self.value = value
            return True


import pydemo
from pydemo import BaseMarker, Countdown, Frozen, Point, Sealed, Tag


def test_constructor():
    assert (Point(1, 2).x, Point(1, 2).y) == (1.0, 2.0)
    assert Point(3).y == 0.0 and Point(x=1, y=2).y == 2.0 and Point(1, y=5).y == 5.0
    with raises(TypeError, match=r"^Point\(\) missing required argument 'x'$"):
        Point()
    with raises(ValueError, match="NaN coordinate"):
        Point(float("nan"))
    with raises(TypeError, match=r"takes at most 2 positional arguments \(3 given\)"):
        Point(1, 2, 3)
    with raises(TypeError, match="unexpected keyword argument 'z'"):
        Point(1, z=3)
    with raises(TypeError, match="multiple values for argument 'x'"):
        Point(1, x=3)
    with raises(TypeError):
        Point("a")
    assert Tag("a").value == 0 and Tag("a", 3).name == "a"


def test_getters_are_read_only():
    point = Point(3.0, 4.0)
    assert point.x == 3.0 and point.y == 4.0
    with raises(AttributeError, match="not writable"):
        point.x = 1.0
    with raises(AttributeError):
        del point.y
    with raises(AttributeError, match="no attribute 'q'"):
        point.q = 1
    with raises(AttributeError):
        point.__dict__


def test_methods():
    point = Point(3.0, 4.0)
    assert point.distance(Point(0)) == 5.0 and point.distance(other=Point.origin()) == 5.0
    assert point.moved(dy=1).y == 5.0 and point.moved(1, 1).x == 4.0 and point.moved().x == 3.0
    assert Point.origin().x == 0.0 and point.origin().y == 0.0
    with raises(TypeError, match="argument 'other': wrong type: int"):
        point.distance(3)
    with raises(TypeError, match="unexpected keyword argument 'dz'"):
        point.moved(dz=1)


def test_wrong_self():
    with raises(TypeError, match="doesn't apply to a 'int' object"):
        Point.distance(1, 2)
    with raises(TypeError, match="doesn't apply to a 'pydemo.Tag' object"):
        Point.distance(Tag("a"), Point(0))
    with raises(TypeError):
        Point.x.__get__(Tag("a"))
    with raises(TypeError):
        Tag.__len__(Point(1))
    with raises(TypeError):
        Point.moved(None)


def test_repr_str_hash():
    point = Point(3.0, 4.0)
    assert repr(point) == "Point(3.0, 4.0)" and str(point) == "Point(3.0, 4.0)"
    assert hash(point) == hash(Point(3, 4)) and len({point, Point(3, 4)}) == 1
    tag = Tag("a", 3)
    assert repr(tag) == 'Tag("a", 3)' and str(tag) == "a" and hash(tag) == 3
    assert hash(Tag("m", -1)) == -2  # -1 is reserved for errors


def test_comparisons_point():
    point = Point(3, 4)
    assert point == Point(3, 4) and not (point != Point(3, 4)) and point != Point(3, 5)
    assert point != 3 and not (point == "x")

    class Sub(Point):
        pass

    assert point == Sub(3, 4) and Sub(3, 4) == point
    for op in ("<", "<=", ">", ">="):
        with raises(TypeError, match="not supported between instances of 'pydemo.Point' and 'pydemo.Point'"):
            eval("point %s point" % op)


def test_comparisons_all_six():
    a, b = Tag("a", 1), Tag("b", 2)
    assert [a < b, a <= b, a == b, a != b, a > b, a >= b] == [True, True, False, True, False, False]
    assert [b < a, b <= a, b == a, b != a, b > a, b >= a] == [False, False, False, True, True, True]
    assert a == Tag("other", 1)

    class SubTag(Tag):
        pass

    assert SubTag("s", 1) == a and a < SubTag("s", 5)
    assert not (a == 1) and a != 1
    with raises(TypeError):
        a < 1
    with raises(TypeError):
        a >= Point(1)


def test_number_protocol():
    point = Point(1, 2)
    assert (point + point).x == 2.0
    assert (1 + point).x == 2.0 and (0.5 + point).y == 2.5  # __radd__
    with raises(TypeError, match=r"unsupported operand type\(s\) for \+: 'pydemo.Point' and 'int'"):
        point + 1
    with raises(TypeError):
        point + "x"
    assert bool(point) and not bool(Point(0, 0))
    tag = Tag("t", 3)
    assert (tag + Tag("u", 2)).value == 5 and (tag + Tag("u", 2)).name == "t+u"
    with raises(TypeError):
        tag + 1
    assert float(tag) == 3.0 and int(tag) == 3 and [10, 20, 30, 40][tag] == 40
    assert bool(tag) and not bool(Tag("z"))
    assert len(point) == 2


def test_sequence_protocol():
    tag = Tag("t", 3)
    assert len(tag) == 3 and tag[0] == 0 and tag[2] == 2 and tag[-1] == 2
    with raises(IndexError, match="out of range"):
        tag[3]
    with raises(TypeError):
        tag["x"]
    assert 2 in tag and 3 not in tag and -1 not in tag
    assert list(tag) == [3, 2, 1]  # __iter__ gives a Countdown
    assert tag(2) == 6 and tag() == 3 and tag(times=4) == 12


def test_iterator():
    countdown = Countdown(2)
    assert next(countdown) == 2 and next(countdown) == 1
    with raises(StopIteration):
        next(countdown)
    assert list(Countdown(3)) == [3, 2, 1] and list(Countdown(0)) == []
    assert [value for value in Countdown(2)] == [2, 1]


def test_class_without_new():
    with raises(TypeError, match="cannot create 'pydemo.Sealed' instances"):
        Sealed()
    assert pydemo.sealed(4).value == 4 and type(pydemo.sealed(4)) is Sealed
    with raises(TypeError, match="cannot create 'pydemo.BaseMarker' instances"):
        BaseMarker()


def test_refused_dunders():
    refused = ["__del__", "__new__", "__init__", "__getattribute__", "__setattr__", "__delattr__"]
    for case, name in enumerate(refused):
        assert pydemo._selftest_refused(case) == "pyttle: method name '%s' is not supported on a native class" % name
    assert pydemo._selftest_refused(6) == (
        "pyttle: method name '__eq__' is not supported on a native class that has __richcmp__"
    )
    assert pydemo._selftest_refused(7) == "pyttle: special method '__len__' needs a native slot on an immutable class"


def test_bases_with_a_dict_or_a_weak_list():
    """In the abi3t flavor each class has its own place for them, and nobody would empty the base's."""
    if pydemo.flavor() == "abi3":
        assert pydemo._selftest_base(False, False) == "created"
    else:
        for own, missing in (((False, False), "dict"), ((True, False), "weakref"), ((False, True), "dict")):
            assert pydemo._selftest_base(*own) == f"pyttle: the base class has `{missing}`, so this class needs it too"
    assert pydemo._selftest_base(True, True) == "created"


def test_uninitialized_instance():
    with raises(RuntimeError, match="^object is not initialized$"):
        pydemo._selftest_uninit()


def test_class_facts():
    assert Point.__module__ == "pydemo" and Point.__name__ == "Point" and Point.__qualname__ == "Point"
    assert Tag.__doc__ == "A named integer that also acts as the sequence 0, 1, .., value - 1."
    assert not hasattr(Point(1), "__dict__")
    assert Point.__init__ is object.__init__


def test_hand_built_class():
    frozen = pydemo.frozen(5)
    assert type(frozen) is Frozen and Frozen.__mro__ == (Frozen, BaseMarker, object)
    assert isinstance(frozen, BaseMarker)
    assert frozen.value == 5 and Frozen.value.__doc__ == "The value."
    assert len(frozen) == 5  # the extra Py_mp_length slot
    assert isinstance(frozen._ptr, int) and frozen._ptr != 0 and Frozen._ptr.__doc__ == "The payload address."
    assert frozen._ptr != pydemo.frozen(5)._ptr
    with raises(AttributeError):
        frozen._ptr = 1
    with raises(AttributeError):
        frozen.value = 1
    with raises(TypeError, match="immutable type"):
        Frozen.value = 1
    with raises(TypeError, match="immutable type"):
        Frozen.extra = 1
    with raises(TypeError):
        del Frozen.value
    with raises(TypeError, match="cannot create 'pydemo.Frozen' instances"):
        Frozen()
    with raises(TypeError, match="not an acceptable base type"):
        type("F2", (Frozen,), {})
    assert Frozen.__doc__ == "An immutable class built by hand."


def test_payload_unchecked_and_is_instance_agree_with_payload():
    assert pydemo.frozen_check(pydemo.frozen(7)) == (7, (True, 7))
    assert pydemo.frozen_check(Point(1)) == (None, (False, None))
    assert pydemo.frozen_check(pydemo.marker()) == (None, (False, None))
    assert pydemo.frozen_check(None) == (None, (False, None))
    assert type(pydemo.marker()) is BaseMarker


def run_standalone():
    tests = [(name, value) for name, value in sorted(globals().items()) if name.startswith("test_") and callable(value)]
    for name, test in tests:
        test()
    print("%s: %d tests passed on Python %s" % (__file__, len(tests), sys.version.split()[0]))


if __name__ == "__main__":
    run_standalone()
