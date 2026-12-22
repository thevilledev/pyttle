"""tools/pyext.py on the fixture workspace: build, import, abi audit, test driver, check-macros, dry runs."""

import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

REAL_ROOT = Path(__file__).resolve().parents[2]


def steps_of(lines):
    """(step, crate) of each `nice -n 15 R STEP .. --crate-name C` line; ("cc", "") for the C compiler."""
    found = []
    for line in lines:
        words = line.split()
        crate = words[words.index("--crate-name") + 1] if "--crate-name" in words else ""
        found.append((words[4], crate) if words[3].endswith("rattle") else (Path(words[3]).name, crate))
    return found


def test_build_shadow_release_imports(workspace, built_fx):
    assert built_fx.is_file()
    code = "import fx; print(fx.answer(20), fx.__file__)"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=workspace.root,
                            env=dict(workspace.env, PYTHONPATH=str(built_fx.parent)))
    assert result.returncode == 0, result.stderr
    answer, path = result.stdout.split()
    assert answer == "41" and path == str(built_fx)


def test_abi_accepts_the_fixture(workspace, built_fx):
    result = workspace.tool("pyext.py", "abi", "fx", check=True)
    assert "fx.abi3.so ok" in result.stdout


def test_abi_rejects_a_symbol_outside_the_limited_api(workspace):
    workspace.tool("pyext.py", "build", "fxbad", "--release", check=True)
    result = workspace.tool("pyext.py", "abi", "fxbad", check=False)
    assert "imports `PyUnicode_AsUTF8`" in result.stdout
    assert "first line must be `#define Py_LIMITED_API 0x030B0000`" in result.stdout


def test_abi_reports_a_missing_build(workspace):
    result = workspace.tool("pyext.py", "abi", "fxalias", check=False)
    assert "_fxa.abi3.so: not built" in result.stdout


def test_abi_reports_a_missing_init_function(workspace, built_fx, tmp_path):
    # The same file checked under a module name it does not export.
    manifest = workspace.root / "rattle.toml"
    original = manifest.read_text()
    try:
        manifest.write_text(original.replace('modules = ["fx"]', 'modules = ["fx", "fy"]'))
        result = workspace.tool("pyext.py", "abi", "fx", check=False)
    finally:
        manifest.write_text(original)
    assert "does not export `PyInit_fy`" in result.stdout


def test_driver_runs_each_file_and_test_abi(workspace, built_fx):
    result = workspace.tool("pyext.py", "test", "fx", "--release", check=True)
    assert "tests/py/fx/test_fx.py: ok" in result.stdout
    assert "tests/py/test_abi.py: ok" in result.stdout  # this repository's: every extension gets it
    assert "2 of 2 files passed" in result.stdout
    others = sum(shutil.which(f"python{version}") is not None for version in ("3.11", "3.12", "3.13", "3.14", "3.15"))
    assert f"{4 + others} passed" in result.stdout  # test_abi.py: skipped only for an interpreter that is missing


def test_driver_checked_mode_and_pytest_arguments(workspace, built_fx):
    probe = workspace.root / "tests" / "py" / "fx" / "test_zz_env.py"
    probe.write_text("import os\n\ndef test_env():\n    assert os.environ['PYTTLE_CHECKED'] == '1'\n"
                     "    assert os.environ['PYEXT_NAME'] == 'fx'\n")
    try:
        result = workspace.tool("pyext.py", "test", "fx", "--release", "--checked", "--no-build", "--", "-k", "env or abi", check=True)
    finally:
        probe.unlink()
    assert "test_zz_env.py: ok" in result.stdout
    assert "tests/py/fx/test_fx.py: no tests" in result.stdout


@pytest.mark.parametrize("how, expected", [("SIGILL", "Rattle panic (SIGILL)"), ("SIGTRAP", "Rattle stack overflow (SIGTRAP)")])
def test_driver_attributes_aborts(workspace, built_fx, how, expected):
    probe = workspace.root / "tests" / "py" / "fx" / "test_zz_abort.py"
    probe.write_text(f"import os, signal\n\ndef test_abort():\n    os.kill(os.getpid(), signal.{how})\n")
    try:
        result = workspace.tool("pyext.py", "test", "fx", "--no-build", check=False)
    finally:
        probe.unlink()
    assert f"tests/py/fx/test_zz_abort.py: {expected}" in result.stdout
    assert "tests/py/fx/test_fx.py: ok" in result.stdout
    assert "Current thread" in result.stderr or "Fatal Python error" in result.stderr  # faulthandler's traceback


def test_driver_on_python_311_without_pytest(workspace, built_fx):
    python = shutil.which("python3.11")
    if python is None:
        pytest.skip("no python3.11")
    result = workspace.tool("pyext.py", "test", "fx", "--no-build", "--python", "python3.11", check=True)
    assert f"{python}): 2 of 2 files passed" in result.stdout


def test_driver_on_several_interpreters(workspace, built_fx):
    other = workspace.root / "build" / "tmp" / "other-python"
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_text(f"#!/bin/sh\nexec {sys.executable} \"$@\"\n")
    other.chmod(0o755)
    result = workspace.tool("pyext.py", "test", "fx", "--no-build", "--python", sys.executable, "--python", other, check=True)
    assert f"{sys.executable}): 2 of 2 files passed" in result.stdout and f"{other}): 2 of 2 files passed" in result.stdout
    # one that says what it is, and runs nothing else
    other.write_text(f"#!/bin/sh\ncase \"$*\" in *Py_GIL_DISABLED*) exec {sys.executable} \"$@\";; esac\nexit 3\n")
    result = workspace.tool("pyext.py", "test", "fx", "--no-build", "--python", other, "--python", sys.executable, check=False)
    assert result.returncode == 1 and "0 of 2 files passed" in result.stdout and "2 of 2 files passed" in result.stdout
    assert f"failed on {other}" in result.stdout
    other.write_text("#!/bin/sh\nexit 3\n")
    result = workspace.tool("pyext.py", "test", "fx", "--no-build", "--python", other, check=False)
    assert f"{other} does not run" in result.stderr


def test_driver_takes_the_interpreter_from_python_ref(workspace, tmp_path):
    result = workspace.tool("pyext.py", "test", "fx", "--no-build", "--dry-run", env={"PYTHON_REF": sys.executable}, check=True)
    assert f"{sys.executable} -X faulthandler -m pytest" in result.stdout
    missing = tmp_path / "nothing" / "python"
    result = workspace.tool("pyext.py", "test", "fx", "--no-build", env={"PYTHON_REF": str(missing)}, check=False)
    assert result.returncode == 1 and f"PYTHON_REF={missing} does not exist" in result.stderr


def test_build_names_output_after_first_module_dry_run(workspace):
    result = workspace.tool("pyext.py", "build", "fxalias", "--backend", "rattle", "--dry-run", check=True)
    assert "--output build/py/rattle/_fxa.abi3.so" in result.stdout
    assert "--stack-size 16777216 --foreign-stack 4194304" in result.stdout  # defaults without manifest keys
    result = workspace.tool("pyext.py", "build", "fxalias", "--dry-run", check=True)
    assert "cp build/shadow/target/debug/libfxalias.so build/py/shadow/_fxa.abi3.so" in result.stdout


def test_stack_options_override_the_manifest(workspace):
    result = workspace.tool("pyext.py", "build", "fx", "--backend", "rattle", "--dry-run", "--stack-size", "4194304",
                            "--foreign-stack", "1048576", check=True)
    assert "--stack-size 4194304 --foreign-stack 1048576" in result.stdout


def test_a_folder_names_every_extension_below_it(workspace, built_fx):
    result = workspace.tool("pyext.py", "test", "crates", "--no-build", "--dry-run", check=True)
    tested = {line.split()[-1] for line in result.stdout.splitlines() if "pytest" in line}
    assert "tests/py/fx/test_fx.py" in tested
    assert "pyext test: 3 of 3 extensions ok" in result.stdout  # fx, fxbad, fxalias; not the lib or the bin
    result = workspace.tool("pyext.py", "test", "tests", "--no-build", check=False)
    assert "neither a crate of" in result.stderr


def test_a_project_outside_the_repository_includes_its_manifest(tmp_path):
    """The set-up of docs/getting-started.md: only the crates that are needed come along, with their C shim."""
    (tmp_path / "rattle.toml").write_text(f'include = ["{REAL_ROOT}/rattle.toml"]\n\n[crates.mine]\npath = "mine"\n'
                                          'deps = ["pyttle"]\nkind = "pyext"\n')
    build = [sys.executable, REAL_ROOT / "tools" / "pyext.py", "build", "mine", "--dry-run"]
    result = subprocess.run([*build, "--backend", "rattle"], capture_output=True, text=True, cwd=tmp_path, env=default_output_env())
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.startswith("nice -n 15 ")][1:]
    assert [crate for step, crate in steps_of(lines) if step == "interface"] == ["pyttle_ffi", "pyttle", "mine"]
    assert str(REAL_ROOT / "crates" / "pyttle" / "csrc" / "pyshim.c") in result.stdout
    subprocess.run([sys.executable, REAL_ROOT / "tools" / "shadow.py", "sync"], check=True, cwd=tmp_path)
    shadow = tmp_path / "build" / "shadow"
    assert sorted(path.parent.name for path in shadow.glob("*/Cargo.toml")) == ["mine", "pyttle", "pyttle_ffi"]
    assert 'license = "Apache-2.0"' in (shadow / "pyttle" / "Cargo.toml").read_text()
    assert "license" not in (shadow / "mine" / "Cargo.toml").read_text()  # not ours to state


def test_rejects_a_crate_that_is_not_a_pyext(workspace):
    result = workspace.tool("pyext.py", "build", "fxlib", check=False)
    assert "is not a pyext crate" in result.stderr


def test_check_macros_counts_items_and_bytes(workspace):
    source = workspace.root / "crates" / "fx" / "src" / "glue.rt"
    small = "pyfunctions! {\n    mod glue_a;\n" + "".join(f"    fn f{i}(x: i64) -> i64 {{ x }}\n" for i in range(3)) + "}\n"
    big = "pyclass! {\n    mod glue_b;\n    class Big(\"fx.Big\") {\n" + "".join(
        f"        fn m{i}(&self) -> i64 {{ {i} }}\n" for i in range(41)) + "    }\n}\n"
    definition = "macro_rules! pyfunctions {\n    ($($t:tt)*) => { pyfunctions!(@munch $($t)*) };\n}\n"
    source.write_text("// pyfunctions! in a comment is not counted\n" + definition + small + big)
    try:
        result = workspace.tool("pyext.py", "check-macros", "fx", check=False)
    finally:
        source.unlink()
    lines = [line for line in result.stdout.splitlines() if "glue.rt" in line]
    assert len(lines) == 2, result.stdout
    assert "pyfunctions! glue_a: 3 items" in lines[0] and "over" not in lines[0] and "more than" not in lines[0]
    assert "pyclass! glue_b: 41 items" in lines[1] and "more than 40 items" in lines[1]
    assert result.returncode == 1


def test_check_macros_on_the_real_pydemo():
    result = subprocess.run([sys.executable, REAL_ROOT / "tools" / "pyext.py", "check-macros", "pydemo"],
                            capture_output=True, text=True, cwd=REAL_ROOT)
    assert result.returncode == 0 and "0 over the limits" in result.stderr, result.stdout + result.stderr


STD_LIBS = ["core", "os", "access", "heap", "global", "alloc", "std"]


def manifest_order(name):
    """`name` and the manifest crates below it, each after its dependencies (depth first, in `deps` order),
    read from the real rattle.toml, so that a new crate below pyttle does not outdate the expectation."""
    import tomllib

    crates = tomllib.loads((REAL_ROOT / "rattle.toml").read_text())["crates"]
    placed = []

    def visit(crate):
        for dep in crates[crate].get("deps", []):
            visit(dep)
        if crate not in placed:
            placed.append(crate)

    visit(name)
    return placed


def default_output_env():
    """The caller's environment without the private-output and toolchain overrides the paths below assume."""
    drop = {"RATTLE", "RATTLE_STD", "RATTLE_OUT", "PYEXT_OUT", "PYEXT_BACKEND"}
    return {key: value for key, value in os.environ.items() if key not in drop}


def test_pydemo_rattle_dry_run_on_the_real_manifest():
    result = subprocess.run([sys.executable, REAL_ROOT / "tools" / "pyext.py", "build", "pydemo", "--backend", "rattle", "--dry-run"],
                            capture_output=True, text=True, cwd=REAL_ROOT, env=default_output_env())
    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.startswith("nice -n 15 ")]
    assert lines[0].endswith("tools/pyapi_gen.py check")  # runs on either backend
    lines = lines[1:]
    order = manifest_order("pydemo")
    assert order[-2:] == ["pyttle", "pydemo"]
    crate_steps = [(step, crate) for crate in order for step in ("interface", "bodies", "object")]
    assert steps_of(lines) == crate_steps + [("imports", "pydemo"), ("cc", ""), ("link", "pydemo")]
    for line in lines[:len(crate_steps)]:
        if " interface " in line or " bodies " in line:
            assert "--max-macro-depth 512 --max-macro-steps 67108864" in line
    cc, link = lines[len(crate_steps) + 1], lines[len(crate_steps) + 2]
    assert "crates/pyttle/csrc/pyshim.c -o build/rattle/pydemo.image.so" in cc
    assert "-Wl,-z,nodelete" in cc and "--no-undefined" not in cc and "-lpython" not in cc
    assert "--image build/rattle/pydemo.image.so --stack-size 16777216 --foreign-stack 4194304" in link
    assert "--output build/py/rattle/pydemo.abi3.so" in link
    objects = link.split("pydemo.abi3.so ")[1].split()
    assert [Path(o).stem for o in objects] == STD_LIBS + order
