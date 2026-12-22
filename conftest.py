"""Lets the extension suites run by hand (`pytest tests/py/pydemo`), without `tools/pyext.py test`: the modules built
for the backend of $PYEXT_BACKEND (default shadow), and for the flavor that this Python needs, are put on sys.path, and the driver's plugin is used."""

import os
import sys
from pathlib import Path

if "PYEXT_NAME" not in os.environ:
    root = Path(__file__).resolve().parent
    built = Path(os.environ["PYEXT_OUT"]).resolve() if os.environ.get("PYEXT_OUT") else root / "build" / "py"
    os.environ.setdefault("PYEXT_ABI", "abi3t" if "t" in sys.abiflags else "abi3")
    folder = os.environ.get("PYEXT_BACKEND", "shadow") + ("-abi3t" if os.environ["PYEXT_ABI"] == "abi3t" else "")
    sys.path[:0] = [str(built / folder), str(root / "tools" / "pytest_plugin")]
    from pyext_plugin import pytest_configure, pytest_report_header  # noqa: F401
