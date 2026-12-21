"""The demo of an extension that has one: `demo.py` in the crate's folder runs, and prints what the README beside it
shows (the first fenced block after `<!-- output -->`, if there is one).

tools/pyext.py test runs this file for every extension whose folder has a demo.py (environment: see test_abi.py).
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = Path(os.environ.get("PYEXT_WORKSPACE") or ROOT)
NAME = os.environ.get("PYEXT_NAME", "")

sys.path.insert(0, str(ROOT / "tools"))
from rattle_manifest import load  # noqa: E402

FOLDER = WORKSPACE / load(WORKSPACE).get(NAME, {}).get("path", "no such crate")
OUTPUT = re.compile(r"<!-- output -->\n```\w*\n(.*?)```", re.S)
pytestmark = pytest.mark.skipif(not (FOLDER / "demo.py").is_file(), reason=f"no demo.py in {FOLDER}")


def test_the_demo_prints_what_the_readme_shows():
    result = subprocess.run([sys.executable, "demo.py"], cwd=FOLDER, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    readme = FOLDER / "README.md"
    shown = OUTPUT.search(readme.read_text()) if readme.is_file() else None
    if shown:
        assert result.stdout == shown.group(1)
