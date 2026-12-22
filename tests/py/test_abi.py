"""ABI of a built extension: symbol audit, strict imports, other interpreters.

tools/pyext.py test runs this file for every extension, also for those of other workspaces. It checks the module
of PYEXT_NAME (default pydemo) of the workspace PYEXT_WORKSPACE (default this repository) on PYEXT_BACKEND
(default shadow) in the flavor PYEXT_ABI (default abi3). Skipped when that file has not been built.
"""

import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = Path(os.environ.get("PYEXT_WORKSPACE") or ROOT)
NAME = os.environ.get("PYEXT_NAME", "pydemo")
BACKEND = os.environ.get("PYEXT_BACKEND", "shadow")

sys.path.insert(0, str(ROOT / "tools"))
from flavors import FLAVORS  # noqa: E402
from rattle_manifest import load  # noqa: E402

MODULE = (load(WORKSPACE).get(NAME, {}).get("modules") or [NAME])[0]
PY_ROOT = Path(os.environ["PYEXT_OUT"]).resolve() if os.environ.get("PYEXT_OUT") else WORKSPACE / "build" / "py"
FLAVOR = FLAVORS[os.environ.get("PYEXT_ABI", "abi3")]
BUILT = FLAVOR.beside(PY_ROOT / BACKEND) / f"{MODULE}{FLAVOR.suffix}"
VERSIONS = {"abi3": ["3.11", "3.12", "3.13", "3.14", "3.15"], "abi3t": ["3.15", "3.15t"]}[FLAVOR.name]
pytestmark = pytest.mark.skipif(not BUILT.is_file(), reason=f"{BUILT} is not built")


def run(python, *options, code, **extra):
    env = {key: value for key, value in os.environ.items() if key not in ("PYTHONPATH", "PYTHONWARNINGS")}
    env.update(PYTHONPATH=str(BUILT.parent), **extra)
    return subprocess.run([python, *options, "-c", code], capture_output=True, text=True, env=env, cwd=WORKSPACE, timeout=120)


def test_symbol_audit():
    result = subprocess.run([sys.executable, ROOT / "tools" / "pyext.py", "abi", NAME, "--backend", BACKEND, "--abi", FLAVOR.name],
                            capture_output=True, text=True, cwd=WORKSPACE, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr


def test_file_is_named_after_the_first_module():
    assert BUILT.name == f"{MODULE}.{FLAVOR}.so"


def test_import_with_warnings_as_errors():
    result = run(sys.executable, code=f"import {MODULE}", PYTHONWARNINGS="error")
    assert result.returncode == 0, result.stderr


def test_import_in_dev_mode():
    code = f"import gc, {MODULE}; assert {MODULE}.__file__ == {str(BUILT)!r}; gc.collect()"
    result = run(sys.executable, "-X", "dev", "-W", "error", code=code)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not sysconfig.get_config_var("Py_GIL_DISABLED"), reason="not a free-threaded build")
def test_the_gil_stays_off():
    """A module that needs the GIL would turn it on, and Python would warn: an error here."""
    result = run(sys.executable, "-W", "error", code=f"import sys, {MODULE}; print(sys._is_gil_enabled())")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


@pytest.mark.parametrize("version", VERSIONS)
def test_same_file_on_every_interpreter(version):
    python = shutil.which(f"python{version}")
    if python is None:
        pytest.skip(f"python{version} is not installed")
    result = run(python, code=f"import {MODULE}; print({MODULE}.__name__)")
    if result.returncode != 0 and "umpy" in result.stderr.strip().split("\n")[-1]:
        pytest.skip(f"{MODULE} needs numpy, which {python} does not have")
    if "needs CPython 3.14.1 or later" in result.stderr:
        pytest.skip(f"{python} is 3.14.0")
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == [MODULE]
