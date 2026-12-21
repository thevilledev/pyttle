import inspect

import pytest

import hello


def test_greet():
    assert hello.greet("Rattle") == "Hello, Rattle!"
    assert hello.greet("you", "?") == hello.greet(punctuation="?", name="you") == "Hello, you?"


def test_docstring_and_signature():
    assert hello.greet.__doc__ == "Greets someone."
    assert str(inspect.signature(hello.greet)) == "(name, punctuation='!')"
    assert str(inspect.signature(hello.mean)) == "(*values)"


def test_containers():
    assert hello.word_counts("to be or not to be") == {"be": 2, "not": 1, "or": 1, "to": 2}
    assert hello.parse_config("a = 1\nb=-2") == {"a": 1, "b": -2}
    assert hello.parse_config("") == {}


def test_varargs():
    assert hello.mean(1, 2.5, 4) == 2.5
    with pytest.raises(ValueError, match="mean of no values"):
        hello.mean()
    with pytest.raises(TypeError):
        hello.mean(1, "2")


def test_argument_errors():
    with pytest.raises(TypeError, match="argument 'name': expected str, got int"):
        hello.greet(3)
    with pytest.raises(TypeError, match=r"greet\(\) missing required argument 'name'"):
        hello.greet()


def test_the_modules_own_exception():
    assert issubclass(hello.ConfigError, ValueError)
    with pytest.raises(hello.ConfigError, match="line 2: expected `key = number`"):
        hello.parse_config("a = 1\nb")


def test_standard_errors_become_python_exceptions(tmp_path):
    with pytest.raises(ValueError, match="invalid digit") as caught:
        hello.parse_config("a = one")
    assert type(caught.value) is ValueError
    with pytest.raises(FileNotFoundError):
        hello.first_line(str(tmp_path / "missing"))
    (tmp_path / "text").write_text("one\ntwo\n")
    assert hello.first_line(str(tmp_path / "text")) == "one"
    (tmp_path / "empty").write_text("")
    assert hello.first_line(str(tmp_path / "empty")) is None
