"""The flavors abi3 and abi3t: which one the tools build for an interpreter, where it goes, what they refuse, and what the
compilers refuse. Interpreters that need not run anything are stood in for by scripts; the compile tests need Python
3.15 or later with headers on PATH."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build" / "tmp" / "flavors"
sys.path.insert(0, str(ROOT / "tools"))
from flavors import ABI3, ABI3T, Interpreter  # noqa: E402


@pytest.fixture()
def python(tmp_path):
    """Makes a stand-in for an interpreter that answers the one question that the tools ask of it."""
    def make(version, free_threaded=False, headers=True):
        name = f"python{version}{'t' if free_threaded else ''}"
        include = tmp_path / name / "include"
        include.mkdir(parents=True)
        if headers:
            (include / "Python.h").write_text("")
        numbers = [int(part) for part in version.split(".")] + [1]
        answer = json.dumps([numbers, free_threaded, str(include), version + ".1"])
        script = tmp_path / name / name
        script.write_text(f"#!/bin/sh\necho '{answer}'\n")
        script.chmod(0o755)
        return script

    return make


def test_what_an_interpreter_loads(python):
    expected = {("3.10",): [], ("3.11",): [ABI3], ("3.14",): [ABI3], ("3.15",): [ABI3, ABI3T], ("3.13", True): [],
                ("3.14", True): [], ("3.15", True): [ABI3T], ("3.16", True): [ABI3T]}
    for name, flavors in expected.items():
        asked = Interpreter(python(*name))
        assert [flavor for flavor in (ABI3, ABI3T) if asked.loads(flavor)] == flavors, name
    assert Interpreter(python("3.17")).flavor() is ABI3 and Interpreter(python("3.17", True)).flavor() is ABI3T
    assert not Interpreter(python("3.18", True)).compiles(ABI3)  # its headers know no abi3
    assert Interpreter(python("3.19")).compiles(ABI3T) and not Interpreter(python("3.20", headers=False)).compiles(ABI3)


def test_where_the_files_go(workspace, python):
    result = workspace.tool("pyext.py", "build", "fxalias", "--dry-run", "--abi", "abi3t", "--headers", python("3.15", True), check=True)
    assert "--abi abi3t --include " in result.stdout
    assert "cp build/shadow/target/abi3t/debug/libfxalias.so build/py/shadow-abi3t/_fxa.abi3t.so" in result.stdout
    headers = python("3.16")
    result = workspace.tool("pyext.py", "build", "fxalias", "--backend", "rattle", "--dry-run", "--abi", "abi3t", "--headers", headers, check=True)
    lines = result.stdout.splitlines()
    for step in ("interface", "bodies"):
        assert any(f" {step} --crate-name fxalias --feature fxalias/abi3t --output build/rattle/abi3t/" in line for line in lines), step
    cc, link = next(line for line in lines if " -shared " in line), lines[-1]
    assert f"-DPy_TARGET_ABI3T=0x030F0000 -I{headers.parent / 'include'} " in cc
    assert "--output build/py/rattle-abi3t/_fxa.abi3t.so" in link


def test_a_run_over_both_kinds_of_interpreters(workspace, python):
    """Each interpreter gets the flavor it needs, and each flavor is built once."""
    regular, free = python("3.15"), python("3.15", True)
    result = workspace.tool("pyext.py", "test", "fxalias", "--dry-run", "--python", regular, "--python", free, "--python", sys.executable, check=True)
    lines = result.stdout.splitlines()
    assert [("--abi abi3t" in line, f"--include {free.parent}" in line) for line in lines if "shadow.py" in line] == [(False, False), (True, False)]
    tests = [line for line in lines if "-m pytest" in line]
    assert {line.split(" -X ")[0].split()[-1]: "/shadow-abi3t:" in line for line in tests} == {
        str(regular): False, str(free): True, sys.executable: False}


@pytest.mark.parametrize("version, abi, message", [
    (("3.14", True), None, "a free-threaded build before 3.15 has no stable ABI"),
    (("3.14", True), "abi3", "a free-threaded build does not load abi3"),
    (("3.15", True), "abi3", "a free-threaded build does not load abi3"),
    (("3.14",), "abi3t", "abi3t needs CPython 3.15 or later"),
    (("3.10",), None, "pyttle needs CPython 3.11 or later"),
])
def test_interpreters_that_cannot_run_a_flavor(workspace, python, version, abi, message):
    result = workspace.tool("pyext.py", "test", "fxalias", "--dry-run", "--python", python(*version), *(["--abi", abi] if abi else []), check=False)
    assert message in result.stderr and "cannot run a module for" in result.stderr


def test_headers_that_do_not_serve(workspace, python):
    for script, abi, message in [(python("3.14"), "abi3t", "has no headers for abi3t"), (python("3.15", True), "abi3", "has no headers for abi3"),
                                 (python("3.16", headers=False), "abi3t", "has no Python.h in")]:
        result = workspace.tool("pyext.py", "build", "fxalias", "--dry-run", "--abi", abi, "--headers", script, check=False)
        assert message in result.stderr


# ---- the module's word on the GIL, and what the compilers refuse ---------------------------------------------------

HEADER = """#![dialect(Rust)]
#![recursion_limit = "512"]
use std::alloc::Heap; // @rattle
#[global_allocator] // @rattle
static HEAP: Heap = Heap; // @rattle
use pyttle::{{PyModule, PyObject, PyResult, PyShared, Python, pyclass, pymodule}};
use std::cell::{{Cell, RefCell}};
use std::rc::Rc;
use std::sync::{{Arc, Mutex, atomic::AtomicI64}};

pub struct Subject {{ field: {field} }}

pyclass! {{
    mod subject_glue;
    class Subject("{name}.Subject"{flags}) {{
        fn here(&self) -> bool {{ let _ = &self.field; true }}
    }}
}}

fn init(_py: Python, module: &PyModule) -> PyResult<()> {{ module.add_class::<Subject>() }}

{extra}
pymodule!(PyInit_{name}, "{name}", "A test.", init{gil_used});
"""


def newest():
    """A Python whose headers serve for abi3t."""
    for name in ("python3.15t", "python3.15", "python3.16t", "python3.16"):
        path = shutil.which(name)
        if path and Interpreter.of(path).compiles(ABI3T):
            return path
    pytest.skip("no headers of Python 3.15 or later")


def build(name, abi, backend="shadow", field="i64", flags="", extra="", gil_used="", dry_run=False, headers=None):
    """Builds a crate of that name, whose class has one field."""
    source = WORK / name / "src" / "lib.rt"
    source.parent.mkdir(parents=True, exist_ok=True)
    text = HEADER.format(name=name, field=field, flags=flags, extra=extra, gil_used=gil_used)
    if not source.is_file() or source.read_text() != text:
        source.write_text(text)
    crates = sorted(path.parent.parent.name for path in WORK.glob("*/src/lib.rt"))
    manifest = f'include = ["{ROOT}/rattle.toml"]\n' + "".join(f'[crates.{crate}]\npath = "{crate}"\ndeps = ["pyttle"]\nkind = "pyext"\n' for crate in crates)
    (WORK / "rattle.toml").write_text(manifest)
    drop = ("PYEXT_OUT", "RATTLE_OUT", "SHADOW_TARGET_DIR", "PYEXT_BACKEND")
    env = {key: value for key, value in os.environ.items() if key not in drop}
    options = ["--abi", abi, "--backend", backend, "--headers", headers or (newest() if abi == "abi3t" else sys.executable)]
    return subprocess.run([sys.executable, ROOT / "tools" / "pyext.py", "build", name, *options, *(["--dry-run"] if dry_run else [])],
                          cwd=WORK, env=env, capture_output=True, text=True, timeout=1800)


FIELDS = {"cell": "Cell<i64>", "refcell": "RefCell<Vec<i64>>", "rc": "Rc<i64>", "object": "Option<PyObject>",
          "nested": "Arc<Mutex<Vec<Rc<i64>>>>", "pointer": "*mut u8"}


@pytest.mark.parametrize("backend", ["shadow", "rattle"])
@pytest.mark.parametrize("flags", ["", ", mutable"])
def test_a_class_that_is_not_made_for_threads_does_not_compile(backend, flags):
    if backend == "rattle" and not (os.environ.get("RATTLE") and os.environ.get("RATTLE_STD")):
        pytest.skip("no Rattle compiler ($RATTLE, $RATTLE_STD)")
    kind = "m" if flags else "f"
    good = build(f"good_{kind}", "abi3t", backend, "(AtomicI64, Mutex<Vec<i64>>, Arc<i64>, Option<PyShared>)", flags)
    assert good.returncode == 0, good.stderr[-3000:]
    for name, field in FIELDS.items():
        name = f"{name}_{kind}"
        bad = build(name, "abi3t", backend, field, flags)
        assert bad.returncode != 0, f"{field} was accepted"
        assert "ThreadSafe" in bad.stderr, bad.stderr[-3000:]
        line = next(number for number, line in enumerate((WORK / name / "src" / "lib.rt").read_text().splitlines(), 1) if line == "pyclass! {")
        assert f"lib.{'rs' if backend == 'shadow' else 'rt'}:{line}:" in bad.stderr  # it points at the class
        if backend == "shadow":
            assert "`Subject`" in bad.stderr
    fine = build(f"cell_{kind}", "abi3", backend, FIELDS["cell"], flags)
    assert fine.returncode == 0, fine.stderr[-3000:]  # and with the GIL it is as good as ever


def test_unsafe_code_needs_a_word_about_the_gil(python):
    unsafe = "pub fn read(at: *const u8) -> u8 {\n    // SAFETY: none\n    unsafe { *at }\n}"
    headers = python("3.15", True)
    silent = build("silent", "abi3t", extra=unsafe, dry_run=True, headers=headers)
    assert silent.returncode == 1 and "silent/src/lib.rt:" in silent.stderr and "`unsafe`, which the compiler cannot check" in silent.stderr
    assert "`gil_used = false` if you made sure of it" in silent.stderr
    for word in ("true", "false"):
        spoken = build("silent", "abi3t", extra=unsafe, gil_used=f", gil_used = {word}", dry_run=True, headers=headers)
        assert spoken.returncode == 0, spoken.stderr
    assert build("silent", "abi3", extra=unsafe, dry_run=True).returncode == 0
    # in a comment, a string or an attribute it is none
    harmless = '// unsafe\nconst TEXT: &str = "unsafe";\n#[unsafe(no_mangle)]\npub extern "C" fn harmless_silent() {}'
    assert build("silent", "abi3t", extra=harmless, dry_run=True, headers=headers).returncode == 0


def test_a_module_that_needs_the_gil_gets_it():
    built = build("needs_gil", "abi3t", gil_used=", gil_used = true")
    assert built.returncode == 0, built.stderr[-3000:]
    script = "import sys, needs_gil; print(sys._is_gil_enabled())"
    for name in ("python3.15t", "python3.16t"):
        if shutil.which(name):
            env = dict(os.environ, PYTHONPATH=str(WORK / "build" / "py" / "shadow-abi3t"))
            result = subprocess.run([name, "-c", script], capture_output=True, text=True, env=env, timeout=60)
            assert result.stdout.strip() == "True" and "has been enabled to load module 'needs_gil'" in result.stderr
            forced = subprocess.run([name, "-X", "gil=0", "-c", script], capture_output=True, text=True, env=env, timeout=60)
            assert forced.stdout.strip() == "False"  # the user has the last word, so the classes are checked all the same
