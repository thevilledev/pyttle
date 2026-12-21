"""Self-test workspace of the build tools: fixture crates and a fixture manifest, on which the tools of this
repository run (they take the workspace from the current folder).

Built once per session under build/tmp/tools_selftest (its shadow target folder survives between runs, so
cargo stays incremental).
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ws"
WORKSPACE = ROOT / "build" / "tmp" / "tools_selftest"
collect_ignore = ["fixtures"]  # the fixture's own test files run inside the workspace, through pyext.py test


class Workspace:
    def __init__(self, root):
        self.root = root
        self.env = dict(os.environ, SHADOW_TARGET_DIR=str(root / "build" / "shadow" / "target"))
        for name in ("PYTTLE_CHECKED", "RATTLE", "RATTLE_STD", "PYEXT_NAME", "PYEXT_BACKEND", "PYEXT_WORKSPACE",
                     "PYEXT_OUT", "RATTLE_OUT", "PYTHON_REF", "PYTHONPATH"):
            self.env.pop(name, None)

    def tool(self, name, *args, check=None, env=None, timeout=900):
        """Runs tools/<name> in the workspace with this interpreter; returns the CompletedProcess."""
        result = subprocess.run([sys.executable, str(ROOT / "tools" / name), *map(str, args)], cwd=self.root,
                                capture_output=True, text=True, env=dict(self.env, **(env or {})), timeout=timeout)
        if check is not None:
            assert (result.returncode == 0) == check, result.stdout + result.stderr
        return result


@pytest.fixture(scope="session")
def workspace():
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    for child in WORKSPACE.iterdir():
        if child.name != "build":
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    shutil.rmtree(WORKSPACE / "build" / "py", ignore_errors=True)
    shutil.rmtree(WORKSPACE / "build" / "rattle", ignore_errors=True)
    shutil.copytree(FIXTURES, WORKSPACE, dirs_exist_ok=True)
    return Workspace(WORKSPACE)


@pytest.fixture(scope="session")
def built_fx(workspace):
    """fx built on the shadow backend in release mode."""
    workspace.tool("pyext.py", "build", "fx", "--backend", "shadow", "--release", check=True)
    return workspace.root / "build" / "py" / "shadow" / "fx.abi3.so"
