import math

import pytest

import starter


def test_greet():
    assert starter.greet("you") == "Hello, you!"
    assert starter.greet("you", punctuation="?") == "Hello, you?"


def test_circle():
    circle = starter.Circle(2)
    assert circle.area == pytest.approx(4 * math.pi)
    assert repr(circle.scaled(1.5)) == "Circle(3.0)"
    with pytest.raises(ValueError, match="must not be negative"):
        starter.Circle(-1)
