import pytest

from polynomial import Poly


def test_construction_and_repr():
    assert repr(Poly(1, 0, 2)) == "Poly(1.0, 0.0, 2.0)"
    assert repr(Poly(1, 2, 0, 0)) == "Poly(1.0, 2.0)"
    assert repr(Poly()) == "Poly()"
    with pytest.raises(TypeError):
        Poly("1")


def test_degree_is_read_only():
    assert Poly(1, 0, 2).degree == 2
    assert Poly(5).degree == 0
    assert Poly().degree is None
    with pytest.raises(AttributeError):
        Poly(1).degree = 3


def test_calls_and_derivative():
    p = Poly(1, 0, 2)
    assert p(3) == 19.0 and p(x=0.5) == 1.5
    assert p.derivative() == Poly(0, 4)
    assert Poly(7).derivative() == Poly().derivative() == Poly()


def test_operators():
    p, q = Poly(1, 1), Poly(-1, 1)
    assert p + q == Poly(0, 2)
    assert p * q == Poly(-1, 0, 1)
    assert p + 1 == 1 + p == Poly(2, 1)
    assert p * 2.0 == 2 * p == Poly(2, 2)
    assert p * Poly() == Poly() and p + Poly() == p
    for bad in ("x", None, [1]):
        with pytest.raises(TypeError, match="unsupported operand"):
            p + bad
        with pytest.raises(TypeError):
            bad * p


def test_from_roots():
    assert Poly.from_roots([1, 2]) == Poly(2, -3, 1)
    assert Poly.from_roots([]) == Poly(1)


def test_sequence_behaviour():
    p = Poly(1, 0, 2)
    assert len(p) == 3 and list(p) == [1.0, 0.0, 2.0] and tuple(p) == (p[0], p[1], p[2])
    assert 2.0 in p
    with pytest.raises(IndexError):
        p[3]
    walk = iter(p)
    assert next(walk) == 1.0 and list(walk) == [0.0, 2.0]


def test_comparison():
    p = Poly(1, 2)
    assert p == Poly(1, 2) and p != Poly(1, 3)
    assert p != "p" and not p == 1
    with pytest.raises(TypeError, match="not ordered"):
        p < p
    with pytest.raises(TypeError, match="unhashable"):  # __richcmp__ without __hash__, as for a Python class
        hash(p)


def test_subclass():
    class Named(Poly):
        name = "p"

    p = Named(1, 2)
    assert isinstance(p, Poly) and p.name == "p" and p(1) == 3.0
    assert type(p + 1) is Poly
