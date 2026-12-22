"""Module facts: import, docstrings, constants, submodules, a second module of the same
shared object, functions made by hand with module::raw_function, refused interpreters."""

import importlib
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import textwrap

import pytest

import pydemo


def test_import_facts():
    assert pydemo.__name__ == "pydemo"
    assert pydemo.__doc__ == "The pyttle demo module."
    assert pydemo.flavor() == os.environ.get("PYEXT_ABI", pydemo.flavor())
    assert pydemo.__file__.endswith(f".{pydemo.flavor()}.so")


ABI3_REFUSAL = ("ImportError pyttle: this file is built for abi3, which free-threaded builds do not have; build it with --abi "
                "abi3t for CPython 3.15t or later")
ABI3T_REFUSAL = "ImportError pyttle: this file is built for abi3t, which needs CPython 3.15 or later"
REFUSED = {"abi3": {version: ABI3_REFUSAL for version in ("3.13t", "3.14t", "3.15t")},
           "abi3t": {version: ABI3T_REFUSAL for version in ("3.14", "3.14t")}}


@pytest.mark.parametrize("version", REFUSED[pydemo.flavor()])
def test_interpreters_of_the_other_flavor_are_refused(version):
    python = shutil.which(f"python{version}")
    if python is None:
        pytest.skip(f"python{version} is not installed")
    # Through the loader, since most of them do not even look at a file with that suffix. For abi3 their objects have
    # another header, so the module has to notice before it reads one.
    script = textwrap.dedent("""
        import importlib.machinery, importlib.util, sys
        loader = importlib.machinery.ExtensionFileLoader("pydemo", sys.argv[1])
        try:
            importlib.util.module_from_spec(importlib.util.spec_from_loader("pydemo", loader))
        except ImportError as error:
            print(type(error).__name__, error)
    """)
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env["PYTTLE_ALLOW_NEWER"] = "1"
    result = subprocess.run([python, "-c", script, pydemo.__file__], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, (result.returncode, result.stderr[-2000:])
    assert result.stdout.strip() == REFUSED[pydemo.flavor()][version]


def test_sub_interpreters_are_refused():
    interpreters = pytest.importorskip("concurrent.interpreters")
    other = interpreters.create()
    try:
        with pytest.raises(interpreters.ExecutionFailed, match="pydemo does not support loading in subinterpreters"):
            other.exec(f"import sys; sys.path.insert(0, {os.path.dirname(pydemo.__file__)!r}); import pydemo")
    finally:
        other.close()
    assert pydemo.add(1, 2) == 3


def test_constants():
    assert pydemo.ANSWER == 42 and type(pydemo.ANSWER) is int
    assert pydemo.RATIO == 0.5
    assert pydemo.NAME == "pydemo"
    assert pydemo.ENABLED is True
    assert pydemo.NOTHING is None


def test_function_names_and_docs():
    assert pydemo.add.__name__ == "add" and pydemo.add.__module__ == "pydemo"
    # The leading space of `/// text` and the final newline are removed.
    assert pydemo.add.__doc__ == "Adds two integers."
    assert pydemo.scale.__doc__ == "Scales `value`, by 2 unless told otherwise."
    assert pydemo.greet.__doc__ is None
    assert pydemo.Point.__doc__ == "A point in the plane."
    assert pydemo.Point.x.__doc__ == "The first coordinate."
    assert pydemo.Point.distance.__doc__ == "The distance to another point."


@pytest.mark.parametrize(
    "raw, cleaned",
    [
        (" Adds two integers.\n", "Adds two integers."),
        (" first\n second\n", "first\nsecond"),
        (" a\n  b\n", "a\n b"),
        ("", ""),
        ("\n", ""),
        ("no space", "no space"),
    ],
)
def test_clean_doc(raw, cleaned):
    assert pydemo._selftest_clean_doc(raw) == cleaned


def test_names_selftest():
    assert pydemo._selftest_names() == []


def test_reimport_gives_same_class():
    point = pydemo.Point
    error = pydemo.DemoError
    saved = sys.modules.pop("pydemo")
    try:
        again = importlib.import_module("pydemo")
        assert again.Point is point
        assert again.DemoError is error
        assert again.add(1, 2) == 3
        assert again is not saved and again.sub is saved.sub is sys.modules["pydemo.sub"]  # the init function ran once
        assert importlib.reload(again) is again and again.Point is point
    finally:
        sys.modules["pydemo"] = saved


def test_submodule():
    import pydemo.sub
    from pydemo import sub

    assert sub is pydemo.sub is sys.modules["pydemo.sub"]
    assert sub.__name__ == "pydemo.sub"
    assert sub.__doc__ == "A submodule made by new_submodule."
    assert sub.VALUE == 7
    assert sub.double(21) == 42
    assert sub.double.__module__ == "pydemo.sub"
    assert pydemo.DeepError.__module__ == "pydemo.sub"


def test_second_module_of_the_same_file():
    loader = importlib.machinery.ExtensionFileLoader("pydemo2", pydemo.__file__)
    spec = importlib.util.spec_from_file_location("pydemo2", pydemo.__file__, loader=loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    assert module.__name__ == "pydemo2"
    assert module.__doc__ == "A second module of the pydemo shared object."
    assert module.ANSWER == 43 and module.NAME == "pydemo2"
    assert module.double(5) == 10
    assert pydemo.ANSWER == 42


def test_raw_function_meth_o_with_self():
    assert pydemo.raw_pair(5) == ("bound", 5)
    assert pydemo.raw_pair.__self__ == "bound"
    assert pydemo.raw_pair.__doc__ == "Returns (self, argument)."
    assert pydemo.raw_pair.__name__ == "raw_pair"
    assert pydemo.raw_pair.__module__ == "pydemo"
    with pytest.raises(TypeError):
        pydemo.raw_pair()
    with pytest.raises(TypeError):
        pydemo.raw_pair(1, 2)


def test_raw_function_fastcall():
    assert pydemo.raw_count() == 0
    assert pydemo.raw_count(1, 2, 3) == 3
    assert pydemo.raw_count.__doc__ is None
    with pytest.raises(TypeError):
        pydemo.raw_count(a=1)


def test_raw_function_null_without_error():
    with pytest.raises(SystemError):
        pydemo.raw_null(1)
