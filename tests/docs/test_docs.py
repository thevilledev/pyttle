"""The code of the documentation compiles and behaves as written, on both backends and in both flavors.

Markers (HTML comments, invisible on the page) say what a fenced block is:

- `<!-- module: NAME -->`: Rattle code. The blocks of one name on a page, joined, are the crate root of extension NAME.
  The six lines that every root starts with (HEADER) are added unless the page shows them.
- `<!-- session: NAME -->`: a Python session, run as a doctest against that extension. The sessions of one page
  share their names, top to bottom. With `abi3` or `abi3t` after the name it holds in that flavor only.
- in docs/getting-started.md and docs/packaging.md, which are followed step by step from an empty folder:
  `<!-- file: PATH -->` writes a file, `<!-- run -->` runs shell commands, `<!-- run: rattle -->` runs them if there is
  a Rattle compiler ($RATTLE and $RATTLE_STD). A `cd` holds for the steps after it.

The Python that runs the tests shows its own flavor. For abi3t, that is else $PYTHON_ABI3T, or python3.15t if it is on
PATH; without NumPy, it cannot run the page about arrays.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PAGES = sorted([ROOT / "README.md", *(ROOT / "docs" / "guide").glob("*.md")])
TUTORIAL, PACKAGING = ROOT / "docs" / "getting-started.md", ROOT / "docs" / "packaging.md"
sys.path.insert(0, str(ROOT / "tools"))
from flavors import FLAVORS, Interpreter  # noqa: E402
WORK = ROOT / "build" / "tmp" / "docs"
BLOCK = re.compile(r"^<!-- (module|session|file|run)(?:: (\S+)(?: (abi3t?))?)? -->\n```[\w-]*\n(.*?)^```$", re.S | re.M)
HEADER = """\
#![dialect(Rust)]
#![recursion_limit = "512"]
use std::alloc::Heap; // @rattle
#[global_allocator] // @rattle
static HEAP: Heap = Heap; // @rattle

"""
DOCTEST = """\
import doctest, sys
name, text = sys.argv[1], open(sys.argv[2]).read()
runner = doctest.DocTestRunner(optionflags=doctest.ELLIPSIS)
runner.run(doctest.DocTestParser().get_doctest(text, {}, name, name, 0))
sys.exit(1 if runner.failures or not runner.tries else 0)
"""


def blocks(page):
    return BLOCK.findall(page.read_text())


def modules(page):
    """name -> (crate root, {flavor: session}) of the extensions a page shows."""
    found = {}
    for kind, name, only, text in blocks(page):
        if kind in ("module", "session"):
            code, sessions = found.setdefault(name, ([], {flavor: [] for flavor in FLAVORS}))
            for part in [code] if kind == "module" else [sessions[flavor] for flavor in FLAVORS if only in ("", flavor)]:
                part.append(text + "\n")
    return {name: ("".join(code if code[0].startswith("#![dialect") else [HEADER, *code]), {flavor: "".join(it) for flavor, it in sessions.items()})
            for name, (code, sessions) in found.items()}


MODULES = {name: (page, *parts) for page in PAGES for name, parts in modules(page).items()}


def have_compiler():
    return bool(os.environ.get("RATTLE") and os.environ.get("RATTLE_STD"))


def environment(**extra):
    drop = ("PYTHONPATH", "PYEXT_OUT", "RATTLE_OUT", "SHADOW_TARGET_DIR", "PYEXT_BACKEND", "PYEXT_NAME", "PYTTLE_CHECKED")
    return dict({key: value for key, value in os.environ.items() if key not in drop}, **extra)


def write_if_changed(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file() or path.read_text() != text:
        path.write_text(text)


def python_for(flavor):
    """The interpreter that shows this flavor."""
    if Interpreter.of(sys.executable).flavor().name == flavor:
        return sys.executable
    python = shutil.which(os.environ.get("PYTHON_ABI3T") or "python3.15t") if flavor == "abi3t" else None
    if python is None:
        pytest.skip(f"no interpreter for {flavor} (tests/docs/test_docs.py)")
    return python


def run_session(name, text, folder, script, python=sys.executable):
    script.write_text(text)
    result = subprocess.run([python, "-c", DOCTEST, name, script], env=environment(PYTHONPATH=str(folder)),
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stdout[-6000:] + result.stderr[-3000:]


@pytest.fixture(scope="session")
def workspace():
    entries = [f'[crates.{name}]\npath = "{name}"\ndeps = ["pyttle"]\nkind = "pyext"\n' for name in MODULES]
    write_if_changed(WORK / "rattle.toml", f'include = ["{ROOT}/rattle.toml"]\n\n' + "\n".join(entries))
    for name, (_, code, _) in MODULES.items():
        write_if_changed(WORK / name / "src" / "lib.rt", code)
    return WORK


def test_no_marker_is_overlooked():
    for page in [*PAGES, TUTORIAL, PACKAGING]:
        marked = re.findall(r"<!-- (?:module|session|file|run)\b", page.read_text())
        assert len(marked) == len(blocks(page)), f"{page}: a marker is not followed by a fenced block at the start of a line"


def test_every_guide_page_has_tested_code():
    assert {page for page, _, _ in MODULES.values()} == {page for page in PAGES if page.name != "README.md" or page.parent == ROOT}
    assert all(code.strip() and all(text.strip() for text in sessions.values()) for _, code, sessions in MODULES.values())


@pytest.mark.parametrize("flavor", FLAVORS)
@pytest.mark.parametrize("backend", ["shadow", "rattle"])
@pytest.mark.parametrize("name", MODULES)
def test_the_pages_code(workspace, name, backend, flavor):
    if backend == "rattle" and not have_compiler():
        pytest.skip("no Rattle compiler ($RATTLE, $RATTLE_STD)")
    python = python_for(flavor)
    page, _, sessions = MODULES[name]
    if "import numpy" in sessions[flavor] and subprocess.run([python, "-c", "import numpy"], capture_output=True).returncode != 0:
        pytest.skip(f"{python} has no NumPy")
    result = subprocess.run([sys.executable, ROOT / "tools" / "pyext.py", "build", name, "--backend", backend, "--abi", flavor,
                             "--python", python], cwd=workspace, env=environment(), capture_output=True, text=True, timeout=1800)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-6000:]
    folder = FLAVORS[flavor].beside(workspace / "build" / "py" / backend)
    run_session(f"{page.name}:{name}", sessions[flavor], folder, workspace / f"{name}-{backend}-{flavor}.txt", python)


def follow(page, folder, env, python, modules):
    """Does what the page says, from `folder` on, and returns how many steps it had. `modules` is where its sessions find the
    extension, or None if it is installed."""
    script, here, ran = folder.parent / "session.txt", folder.parent / "here", 0
    for kind, name, _, text in blocks(page):
        if kind == "file":
            write_if_changed(folder / name, text)
        elif kind == "run" and (name != "rattle" or have_compiler()):
            result = subprocess.run(["sh", "-eu", "-c", text + '\npwd >"$0"', here], cwd=folder, env=env, capture_output=True,
                                    text=True, timeout=1800)
            assert result.returncode == 0, text + result.stdout[-3000:] + result.stderr[-3000:]
            folder = Path(here.read_text().rstrip("\n"))
            ran += 1
        elif kind == "session":
            run_session(f"{page.name}:{name}", text, modules or "", script, python)
            ran += 1
    return ran


def test_the_tutorial_step_by_step():
    """docs/getting-started.md, from the empty folder `my-project`, beside a link `pyttle` to this repository."""
    work = ROOT / "build" / "tmp" / "tutorial"
    project = work / "my-project"
    for child in project.iterdir() if project.is_dir() else []:
        if child.name != "build":  # kept, so that cargo stays incremental
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    shutil.rmtree(project / "build" / "py", ignore_errors=True)
    (project / "build").mkdir(parents=True, exist_ok=True)
    if not (work / "pyttle").is_symlink():
        (work / "pyttle").symlink_to(ROOT)
    # `python3` of the page is the interpreter that runs this test
    write_if_changed(work / "bin" / "python3", f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (work / "bin" / "python3").chmod(0o755)
    env = environment(PATH=f"{work / 'bin'}{os.pathsep}{os.environ['PATH']}")
    built = Interpreter.of(sys.executable).flavor().beside(project / "build" / "py" / "shadow")
    assert follow(TUTORIAL, project, env, sys.executable, built) >= 5


def test_the_packaging_page_step_by_step():
    """docs/packaging.md, in a virtual environment that has pyttle from this repository, and the pytest that runs this test."""
    work = ROOT / "build" / "tmp" / "packaging-page"
    shutil.rmtree(work, ignore_errors=True)
    (work / "start").mkdir(parents=True)
    subprocess.run([sys.executable, "-m", "venv", work / "venv"], check=True)
    python = work / "venv" / "bin" / "python3"
    env = environment(PATH=f"{python.parent}{os.pathsep}{os.environ['PATH']}", VIRTUAL_ENV=str(work / "venv"), PIP_NO_INDEX="1")
    subprocess.run([python, "-m", "pip", "install", "-q", ROOT], check=True, env=env)
    site = Path(pytest.__file__).parents[1]
    packages = next((work / "venv" / "lib").glob("python*")) / "site-packages"
    for pattern in ("pytest", "_pytest", "pluggy*", "iniconfig", "packaging", "pygments", "py.py"):
        for path in site.glob(pattern):
            (packages / path.name).symlink_to(path)
    assert follow(PACKAGING, work / "start", env, python, None) == 6
    assert len(list((work / "start" / "fastmath" / "dist").iterdir())) == 4  # a wheel and an sdist of each version
