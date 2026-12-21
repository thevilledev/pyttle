"""The self-test module, imported the way tools/pyext.py test imports every pyext."""

import pytest

import fx


def test_answer():
    assert fx.answer(20) == 41
    assert fx.answer(-1) == -1


def test_wrong_type():
    with pytest.raises(TypeError):
        fx.answer("20")


def test_module_file():
    assert fx.__file__.endswith("fx.abi3.so")
