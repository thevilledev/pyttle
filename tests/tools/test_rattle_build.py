"""tools/rattle-build: recipe order on the real manifest (dry run only) and the
step logic on the fixture workspace with a stand-in compiler that only writes its output files. One test runs the
real compiler, if $RATTLE and $RATTLE_STD name one."""

import os
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

import pytest

REAL_ROOT = Path(__file__).resolve().parents[2]
LIBS = ["core", "os", "access", "heap", "global", "alloc", "std"]


def dry_run(root, *args):
    result = subprocess.run([sys.executable, REAL_ROOT / "tools" / "rattle-build", "--dry-run", *args], capture_output=True,
                            text=True, cwd=root)
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def commands(lines):
    """(step, crate, words) of every compiler command of a dry run."""
    found = []
    for line in lines:
        words = line.split()
        if words[:3] == ["nice", "-n", "15"] and words[3].endswith("rattle"):
            found.append((words[4], words[words.index("--crate-name") + 1], words))
    return found


def manifest(root):
    with open(root / "rattle.toml", "rb") as handle:
        return tomllib.load(handle)["crates"]


def closure(crates, name):
    seen, stack = set(), [name]
    while stack:
        current = stack.pop()
        if current not in seen:
            seen.add(current)
            stack.extend(crates[current].get("deps", []))
    return seen


def test_dry_run_in_dependency_order(workspace):
    crates = manifest(workspace.root)
    found = commands(dry_run(workspace.root, "fxbin"))
    built = [crate for step, crate, _ in found if step == "interface"]
    assert set(built) == closure(crates, "fxbin") and built[-1] == "fxbin"
    position = {crate: index for index, crate in enumerate(built)}
    for crate in built:
        for dep in crates[crate].get("deps", []):
            assert position[dep] < position[crate], f"{dep} must come before {crate}"
    # Each crate: interface, bodies, object, in that order and together.
    assert [step for step, _, _ in found[:-1]] == ["interface", "bodies", "object"] * len(built)
    for step, crate, words in found:
        if step in ("interface", "bodies"):
            direct = ["core", "std"] + crates[crate].get("deps", [])
            assert [Path(words[i + 1]).stem for i, w in enumerate(words) if w == "--interface"] == direct
            assert "--max-macro-depth" in words
        if step == "object":
            exports = [Path(w).stem for w in words if w.endswith(".rtg")]
            assert exports[: len(LIBS)] == LIBS and set(exports[len(LIBS):]) == closure(crates, crate) - {crate}
    step, crate, words = found[-1]
    assert (step, crate) == ("link", "fxbin") and "--unproved" in words
    assert words[words.index("--output") + 1] == "build/rattle/bin/fxbin"
    objects = [Path(w).stem for w in words if w.endswith(".rts")]
    assert objects == LIBS + built


def test_dry_run_is_a_shell_script_that_names_placeholders(workspace):
    lines = dry_run(workspace.root, "fxbin")
    assert lines[0] == f"cd {workspace.root}"
    script = "\n".join(lines)
    assert subprocess.run(["bash", "-n"], input=script, text=True).returncode == 0
    assert "build/rattle/empty/fxghost/lib.rt" in script  # a crate without sources becomes an empty library


def test_release_dry_run_links_one_whole_program_object(workspace):
    found = commands(dry_run(workspace.root, "--release", "fxbin"))
    assert "object" not in [step for step, crate, _ in found if crate != "fxbin"]
    objects = [words for step, crate, words in found if step == "object"]
    assert len(objects) == 1 and "-O3" in objects[0] and "--whole-program" in objects[0]
    assert {Path(w).stem for w in objects[0] if w.endswith(".rtb")} == set(LIBS) | {"fxlib", "fxghost", "fxbin"}
    link = found[-1][2]
    assert [w for w in link if w.endswith(".rts")] == ["build/rattle/fxbin.program.rts"]


def test_pyext_crate_delegates_to_link_pyext():
    found = commands(dry_run(REAL_ROOT, "pydemo"))
    assert [step for step, _, _ in found][-2:] == ["imports", "link"]
    link = found[-1][2]
    assert " ".join(link).count("--stack-size 16777216 --foreign-stack 4194304") == 1
    assert "build/py/rattle/pydemo.abi3.so" in link


def test_unknown_crate_and_cycle(workspace):
    result = subprocess.run([sys.executable, REAL_ROOT / "tools" / "rattle-build", "--dry-run", "nosuch"],
                            capture_output=True, text=True, cwd=workspace.root)
    assert result.returncode == 1 and "no crate named `nosuch`" in result.stderr
    manifest_file = workspace.root / "rattle.toml"
    original = manifest_file.read_text()
    try:
        manifest_file.write_text(original.replace('path = "crates/fxlib"\ndeps = []', 'path = "crates/fxlib"\ndeps = ["fxghost"]'))
        result = subprocess.run([sys.executable, REAL_ROOT / "tools" / "rattle-build", "--dry-run", "fxbin"],
                                capture_output=True, text=True, cwd=workspace.root)
    finally:
        manifest_file.write_text(original)
    assert result.returncode == 1 and "dependency cycle" in result.stderr


FAKE_RATTLE = """\
#!{python}
# Stand-in compiler: writes every output it is asked for and logs its arguments.
import sys
from pathlib import Path
args = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(" ".join(args) + "\\n")
for flag in ("--output", "--codegen-output", "--export-output"):
    if flag in args:
        Path(args[args.index(flag) + 1]).write_text("fake " + args[0])
"""


@pytest.fixture()
def fake_toolchain(workspace, tmp_path):
    log = tmp_path / "log"
    rattle = tmp_path / "rattle"
    rattle.write_text(FAKE_RATTLE.format(python=sys.executable, log=str(log)))
    rattle.chmod(0o755)
    cc = tmp_path / "cc"
    cc.write_text(FAKE_RATTLE.format(python=sys.executable, log=str(log)).replace('"--output"', '"-o"'))
    cc.chmod(0o755)
    std = tmp_path / "std"
    std.mkdir()
    for crate in LIBS:
        for extension in ("rti", "rtc", "rtg", "rts", "rtb"):
            (std / f"{crate}.{extension}").write_text("prebuilt")
    out = tmp_path / "out"
    env = {"RATTLE": str(rattle), "RATTLE_STD": str(std), "CC": str(cc)}
    return log, out, env


def run_build(workspace, out, env, *args):
    result = workspace.tool("rattle-build", "--no-nice", "--out", out, *args, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def test_build_runs_steps_and_skips_what_is_up_to_date(workspace, fake_toolchain):
    log, out, env = fake_toolchain
    run_build(workspace, out, env, "fxbin")
    first = log.read_text().splitlines()
    assert [line.split()[0] for line in first] == ["interface", "bodies", "object"] * 3 + ["link"]
    assert [line.split()[2] for line in first if line.startswith("interface")] == ["fxlib", "fxghost", "fxbin"]
    assert (out / "empty" / "fxghost" / "lib.rt").read_text() == "#![dialect(Rust)]\n"
    assert (out / "core.rts").read_text() == "prebuilt" and (workspace.root / "build" / "rattle" / "bin").exists() is False
    assert (out / "bin" / "fxbin").read_text() == "fake link"
    log.write_text("")
    run_build(workspace, out, env, "fxbin")
    assert log.read_text() == ""  # nothing changed
    source = workspace.root / "crates" / "fxbin" / "src" / "main.rt"
    source.write_text(source.read_text() + "\n")
    run_build(workspace, out, env, "fxbin")
    assert [line.split()[:3] for line in log.read_text().splitlines()] == [
        ["interface", "--crate-name", "fxbin"], ["bodies", "--crate-name", "fxbin"], ["object", "--crate-name", "fxbin"],
        ["link", "--unproved", "--crate-name"]]
    log.write_text("")
    run_build(workspace, out, env, "--force", "fxlib")
    assert [line.split()[0] for line in log.read_text().splitlines()] == ["interface", "bodies", "object"]


def test_pyext_build_relinks_the_image_only_when_needed(workspace, fake_toolchain):
    log, out, env = fake_toolchain
    run_build(workspace, out, env, "fx")
    steps = [line.split()[0] for line in log.read_text().splitlines()]
    assert steps[-3:] == ["imports", "-shared", "link"]
    assert (workspace.root / "build" / "py" / "rattle" / "fx.abi3.so").read_text() == "fake link"
    log.write_text("")
    run_build(workspace, out, env, "--force", "fx")
    steps = [line.split()[0] for line in log.read_text().splitlines()]
    assert "-shared" not in steps and steps[-2:] == ["imports", "link"]
    shim = workspace.root / "crates" / "fx" / "csrc" / "fxshim.c"
    shim.touch()
    log.write_text("")
    run_build(workspace, out, env, "--force", "fx")
    assert "-shared" in [line.split()[0] for line in log.read_text().splitlines()]


def test_missing_compiler_is_an_error(workspace, tmp_path):
    result = workspace.tool("rattle-build", "--out", tmp_path, "fxlib", env={"RATTLE": str(tmp_path / "none")})
    assert result.returncode == 1 and "no compiler at" in result.stderr


def test_missing_standard_library_names_the_script(workspace, fake_toolchain, tmp_path):
    log, out, env = fake_toolchain
    (Path(env["RATTLE_STD"]) / "heap.rtg").unlink()
    result = workspace.tool("rattle-build", "--no-nice", "--out", out, "fxlib", env=env)
    assert result.returncode == 1 and "heap.rtg is missing" in result.stderr and "tools/rattle-std.sh" in result.stderr
    assert log.exists() is False  # nothing was compiled


def test_unit_tests_of_a_crate_on_the_real_compiler(workspace, tmp_path):
    env = {name: os.environ.get(name, "") for name in ("RATTLE", "RATTLE_STD")}
    if not all(env.values()):
        pytest.skip("no Rattle compiler ($RATTLE, $RATTLE_STD)")
    result = workspace.tool("rattle-build", "--out", tmp_path, "--test", "fxlib", env=env, check=True)
    assert "fxlib: 1 passed, 0 failed, 0 ignored (rattle)" in result.stdout
    result = workspace.tool("rattle-build", "--out", tmp_path, "--test", "fx", env=env, check=False)
    assert "has foreign imports" in result.stderr or "fx: 0 passed" in result.stdout
