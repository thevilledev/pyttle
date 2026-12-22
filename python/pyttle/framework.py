"""Where pyttle's own crates and tools are, and the tools as modules.

An installed package has them in its folder framework/, laid out as in the repository. In a checkout they are the
repository's.
"""

import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE / "framework" if (HERE / "framework").is_dir() else HERE.parents[1]
# What the package holds of the repository.
CONTENTS = ["LICENSE", "NOTICE", "rattle.toml", "crates/pyttle", "crates/pyttle_ffi", "tools", "tests/py/test_abi.py",
            "tests/py/test_demo.py"]

sys.path.insert(0, str(ROOT / "tools"))
# pyext.py loads rattle-build, which is no .py file: pip would not know its bytecode, and leave it behind.
writes, sys.dont_write_bytecode = sys.dont_write_bytecode, True
import pyext  # noqa: E402

sys.dont_write_bytecode = writes
from flavors import FLAVORS  # noqa: E402
from rattle_manifest import ManifestError  # noqa: E402

BuildError = pyext.BuildError
__all__ = ["BuildError", "CONTENTS", "FLAVORS", "ManifestError", "ROOT", "files_below", "digest", "pyext"]


def files_below(folder):
    """The files in a folder, without those that Python leaves there, sorted."""
    return sorted(path for path in folder.rglob("*") if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc")


def digest():
    """Tells versions of the framework apart, whatever the times of their files are."""
    found = hashlib.sha256()
    for path in files_below(ROOT / "crates"):
        found.update(f"{path.relative_to(ROOT)}\0{path.stat().st_size}\0".encode() + path.read_bytes())
    return found.hexdigest()
