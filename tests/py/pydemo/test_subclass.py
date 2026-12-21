"""Python subclasses of native classes, and the type-confusion set: every way Python
code can pair an object with the wrong native class must be a TypeError. Also runs without pytest and numpy
(`python test_subclass.py`), so that older interpreters check the same .so."""

import copy
import gc
import pickle
import re
import sys
import weakref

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
from pydemo import BaseMarker, Frozen, Point, Sealed, Tag


class Slotted(Point):
    __slots__ = ()

    def norm(self):
        return (self.x**2 + self.y**2) ** 0.5


class Dicty(Point):
    def __init__(self, *args, **kwargs):
        self.tag = "t"


class Overriding(Point):
    def distance(self, other):
        return 2 * super().distance(other)

    def __repr__(self):
        return "Overriding(" + super().__repr__() + ")"


class SlottedTag(Tag):
    __slots__ = ()


def test_slotted_subclass():
    sub = Slotted(3, 4)
    assert sub.norm() == 5.0 and type(sub) is Slotted and sub == Point(3, 4)
    assert isinstance(sub, Point) and issubclass(Slotted, Point) and not issubclass(Point, Slotted)
    assert not hasattr(sub, "__dict__")
    with raises(AttributeError):
        sub.other = 1
    assert (sub + sub).x == 6.0 and type(sub + sub) is Point
    assert repr(sub) == "Point(3.0, 4.0)" and len(sub) == 2


def test_dict_subclass_with_init():
    dicty = Dicty(1, 2)
    assert dicty.tag == "t" and dicty.x == 1.0
    dicty.extra = 5
    assert dicty.__dict__ == {"tag": "t", "extra": 5}


def test_overriding_and_super():
    sub = Overriding(3, 4)
    assert sub.distance(Point(0)) == 10.0 and repr(sub) == "Overriding(Point(3.0, 4.0))"
    assert Point.distance(sub, Point(0)) == 5.0


def test_native_factory_with_subclass():
    made = pydemo.point_of(Slotted, 6, 8)
    assert type(made) is Slotted and made.norm() == 10.0
    dicty = pydemo.point_of(Dicty, 1, 2)
    assert type(dicty) is Dicty and not hasattr(dicty, "tag")  # __init__ is not called
    dicty.tag = 5
    assert pydemo.point_of(Point, 1, 2) == Point(1, 2)
    with raises(TypeError, match="type is not a subtype of the class"):
        pydemo.point_of(int, 1, 2)
    with raises(TypeError, match="type is not a subtype of the class"):
        pydemo.point_of(Tag, 1, 2)
    with raises(TypeError, match="expected a type, got int"):
        pydemo.point_of(3, 1, 2)
    with raises(TypeError):
        pydemo.point_of(Point(1), 1, 2)


def test_subclass_of_class_without_new():
    class SubSealed(Sealed):
        pass

    with raises(TypeError, match="cannot create"):
        SubSealed()
    made = pydemo.sealed_of(SubSealed, 3)
    assert type(made) is SubSealed and made.value == 3
    with raises(TypeError):
        pydemo.sealed_of(Point, 3)
    with raises(TypeError):
        pydemo.sealed_of("x", 3)


def test_subclass_del_runs():
    log = []

    class Logged(Point):
        def __del__(self):
            log.append(self.x)

    Logged(7)
    gc.collect()
    assert log == [7.0]


def test_weakrefs():
    point = Point(1)
    ref = weakref.ref(point)
    assert ref() is point
    del point
    gc.collect()
    assert ref() is None
    sub = Slotted(1)
    ref = weakref.ref(sub)
    del sub
    assert ref() is None
    with raises(TypeError, match="cannot create weak reference"):
        weakref.ref(Tag("a"))
    with raises(TypeError):
        weakref.ref(SlottedTag("a"))
    with raises(TypeError):
        weakref.ref(pydemo.sealed(1))


def test_pickle_and_copy():
    with raises(TypeError, match="cannot pickle 'pydemo.Point' object"):
        pickle.dumps(Point(1, 2))
    with raises(TypeError):
        pickle.dumps(Dicty(1, 2))
    tag = Tag("a", 3)
    for protocol in range(pickle.HIGHEST_PROTOCOL + 1):
        again = pickle.loads(pickle.dumps(tag, protocol))
        assert type(again) is Tag and (again.name, again.value) == ("a", 3)
    assert type(pickle.loads(pickle.dumps(SlottedTag("s", 1)))) is Tag  # __reduce__ names Tag
    assert copy.copy(tag) == tag and copy.deepcopy(tag) == tag and copy.deepcopy(tag) is not tag
    with raises(TypeError):
        copy.copy(Point(1))
    with raises(TypeError):
        copy.deepcopy(Point(1))


def test_isinstance_issubclass():
    assert isinstance(Slotted(1), Point) and not isinstance(Point(1), Slotted)
    assert not isinstance(Tag("a"), Point) and not issubclass(Tag, Point)
    assert issubclass(Frozen, BaseMarker) and isinstance(pydemo.frozen(1), BaseMarker)


def test_cyclic_garbage():
    log = []

    class Cyclic(Point):
        def __del__(self):
            log.append(1)

    refs = []
    for index in range(100):
        first, second = Cyclic(index), Cyclic(index)
        first.other, second.other = second, first
        refs.append(weakref.ref(first))
    del first, second
    gc.collect()
    assert len(log) == 200 and all(ref() is None for ref in refs)


def set_class(obj, cls):
    obj.__class__ = cls


def set_bases(cls, bases):
    cls.__bases__ = bases


def test_class_assignment_between_native_classes():
    class TagDict(Tag):
        pass

    class PointDict(Point):
        pass

    cases = [
        (Point(1), Tag), (Tag("a"), Point), (Point(1), Sealed), (Tag("a"), Sealed), (pydemo.sealed(1), Point),
        (Slotted(1), SlottedTag), (SlottedTag("a"), Slotted), (PointDict(1), TagDict), (TagDict("a"), PointDict),
        (Slotted(1), TagDict), (PointDict(1), Slotted), (Point(1), PointDict),
        (pydemo.marker(), Frozen), (pydemo.frozen(1), BaseMarker), (Point(1), Frozen),
    ]
    for obj, cls in cases:
        with raises(TypeError):
            set_class(obj, cls)
    # Between two Python subclasses of one native class with the same layout the payload type is the same.
    class Other(Point):
        __slots__ = ()

    sub = Slotted(3, 4)
    set_class(sub, Other)
    assert type(sub) is Other and sub.distance(Point(0)) == 5.0


def test_bases_assignment():
    class A(Point):
        __slots__ = ()

    class B(Tag):
        __slots__ = ()

    class C(Point):
        pass

    for cls, bases in [(A, (Tag,)), (B, (Point,)), (A, (Sealed,)), (C, (Tag,)), (B, (BaseMarker,)), (A, (object,))]:
        with raises(TypeError):
            set_bases(cls, bases)
    assert A.__bases__ == (Point,) and A(1).x == 1.0


def test_object_new():
    with raises(TypeError, match="is not safe"):
        object.__new__(Point)
    with raises(TypeError):
        object.__new__(Slotted)
    with raises(TypeError, match="cannot create|is not safe"):  # the text depends on the CPython version
        object.__new__(Sealed)
    with raises(TypeError):
        object.__new__(Frozen)
    with raises(TypeError):
        Point.__new__(Tag, 1)
    with raises(TypeError):
        Point.__new__(int, 1)
    assert type(Point.__new__(Slotted, 1)) is Slotted


def test_foreign_self():
    with raises(TypeError):
        Point.distance(Tag("a"), Point(1))
    with raises(TypeError):
        Point.x.__get__(Tag("a"))
    with raises(TypeError):
        Tag.value.__get__(Point(1))
    with raises(TypeError):
        Frozen.value.__get__(pydemo.marker())
    with raises(TypeError):
        Point.__repr__(Tag("a"))
    with raises(TypeError):
        Point.__dict__["moved"](Tag("a"))


def test_rebinding_and_deleting_dunders():
    point = Point(1)
    original = Point.__dict__["__len__"]
    try:
        del Point.__len__
        with raises(TypeError):
            len(point)
        Point.__len__ = lambda self: 7
        assert len(point) == 7
    finally:
        Point.__len__ = original
    assert len(point) == 2
    original = Tag.__dict__["__getitem__"]
    try:
        Tag.__getitem__ = lambda self, index: "patched"
        assert Tag("a", 3)[0] == "patched"
        del Tag.__getitem__
        with raises(TypeError):
            Tag("a", 3)[0]
    finally:
        Tag.__getitem__ = original
    assert Tag("a", 3)[1] == 1


def run_standalone():
    tests = [(name, value) for name, value in sorted(globals().items()) if name.startswith("test_") and callable(value)]
    for name, test in tests:
        test()
    print("%s: %d tests passed on Python %s" % (__file__, len(tests), sys.version.split()[0]))


if __name__ == "__main__":
    run_standalone()
