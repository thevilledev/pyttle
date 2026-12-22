"""The licenses that a wheel carries besides the project's own: a module contains pyttle and the standard library of the
compiler that made it (NOTICE says more). The texts come from the toolchain, never from memory; what is missing there is
reported by the build.
"""

import os
import subprocess
from pathlib import Path

from .framework import ROOT, pyext

NAMES = ("LICENSE", "UNLICENSE", "COPYING", "COPYRIGHT", "NOTICE")


def collect(backend, project):
    """({path in the wheel's folder licenses/: file}, what is missing or None)."""
    found, missing = rust() if backend == "rustc" else rattle(project)
    return {f"third-party/{path}": file for path, file in {"pyttle/LICENSE": ROOT / "LICENSE", "pyttle/NOTICE": ROOT / "NOTICE", **found}.items()}, missing


def rust():
    """The notices of Rust's library and of the crates in it, and the licenses that they name."""
    asked = subprocess.run(["rustc", "--print", "sysroot"], capture_output=True, text=True)
    folder = Path(asked.stdout.strip()) / "share" / "doc" / "rust"
    notices = folder / "COPYRIGHT-library.html"
    if asked.returncode != 0 or not notices.is_file():
        return {}, f"the notices of Rust's standard library: there is no {notices}"
    text = notices.read_text(encoding="utf-8")
    named = [path for path in sorted((folder / "licenses").glob("*.txt")) if path.stem in text]
    return {f"rust/{path.relative_to(folder).as_posix()}": path for path in [notices, *named]}, None


def rattle(project):
    """The notices of Rattle and the licenses below its library: from the folder licenses/ that tools/rattle-std.sh makes
    in $RATTLE_STD, else from the checkout that the compiler lies in."""
    collected = pyext.rb.default_std(project) / "licenses"
    if (collected / "rattle" / "NOTICE").is_file():
        texts = [path for path in collected.rglob("*") if path.is_file()]
        return {f"rattle/{path.relative_to(collected).as_posix()}": path for path in sorted(texts)}, None
    for module in pyext.rb.default_rattle(project).resolve().parents:
        if (module / "MODULE.bazel").is_file() and (module / "NOTICE").is_file() and (module / "library").is_dir():
            checkout = module.parent
            texts = [folder / name for folder in (checkout, module) for name in ("LICENSE", "NOTICE")]
            texts += [path for path in (module / "library").rglob("*") if path.name.startswith(NAMES)]
            return {f"rattle/{path.relative_to(checkout).as_posix()}": path for path in sorted(texts) if path.is_file()}, None
    return {}, (f"the notices of Rattle's standard library: there is no {collected}. `sh tools/rattle-std.sh --licenses "
                f"RATTLE_CHECKOUT {os.environ.get('RATTLE_STD', 'DIR')}` makes it")
