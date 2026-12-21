"""tools/rattle-std.sh: --check, argument errors, and both ways to collect the library: from what the
bootstrap leaves (with a stand-in compiler), and with a stand-in `bazel` that leaves the files where the real build
leaves them (bazel-bin/library/C/C.EXT, the .rts a link)."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "rattle-std.sh"
LIBS = ["core", "os", "access", "heap", "global", "alloc", "std"]
EXTS = ["rti", "rtc", "rtb", "rtg", "rts"]

FAKE_BAZEL = """#!/bin/sh
# Stand-in for `bazel build --output_groups=code //library/C ...`: logs its arguments, writes the outputs.
echo "$@" >> "$BAZEL_LOG"
[ "$1" = build ] && [ "$2" = --output_groups=code ] || exit 3
shift 2
for target in "$@"; do
    c=${target#//library/}
    mkdir -p "bazel-bin/library/$c"
    for e in rti rtc rtb rtg rto; do echo "$c $e" > "bazel-bin/library/$c/$c.$e"; chmod a-w "bazel-bin/library/$c/$c.$e"; done
    ln -sf "$c.rto" "bazel-bin/library/$c/$c.rts"
done
"""


def run(*args, env=None):
    return subprocess.run(["sh", str(SCRIPT), *map(str, args)], capture_output=True, text=True, env=dict(os.environ, **(env or {})))


def full_folder(path):
    path.mkdir(parents=True)
    for c in LIBS:
        for e in EXTS:
            (path / f"{c}.{e}").write_text(f"{c} {e}")
    return path


def test_check_accepts_a_complete_folder(tmp_path):
    result = run("--check", full_folder(tmp_path / "std"))
    assert result.returncode == 0 and "has all 35 files" in result.stdout


def test_check_names_missing_and_empty_files(tmp_path):
    std = full_folder(tmp_path / "std")
    (std / "heap.rtg").unlink()
    (std / "alloc.rts").write_text("")
    result = run("--check", std)
    assert result.returncode == 1
    assert f"missing or empty: {std}/heap.rtg" in result.stderr and f"missing or empty: {std}/alloc.rts" in result.stderr
    assert "2 of 35 files missing" in result.stderr


def test_check_on_the_folder_of_rattle_std():
    std = os.environ.get("RATTLE_STD")
    if not std or not Path(std).is_dir():
        pytest.skip("RATTLE_STD does not name a standard-library folder")
    assert run("--check", std).returncode == 0


def test_usage_and_a_folder_that_is_no_checkout(tmp_path):
    assert run().returncode == 2 and "RATTLE_CHECKOUT OUT_DIR" in run().stderr
    assert run("--check").returncode == 2
    result = run(tmp_path, tmp_path / "out")
    assert result.returncode == 1 and "is not a Rattle checkout" in result.stderr


def make_checkout(tmp_path, compiler=True):
    module = tmp_path / "rattle-src" / "rattle"
    (module / "build").mkdir(parents=True)
    (module / "MODULE.bazel").write_text("")
    if compiler:
        (module / "build" / "rattle").write_text("#!/bin/sh\n")
        (module / "build" / "rattle").chmod(0o755)
    bazel = tmp_path / "bazel"
    bazel.write_text(FAKE_BAZEL)
    bazel.chmod(0o755)
    return module, {"BAZEL": str(bazel), "BAZEL_LOG": str(tmp_path / "bazel.log")}


def test_needs_a_bootstrapped_compiler(tmp_path):
    module, env = make_checkout(tmp_path, compiler=False)
    result = run(module.parent, tmp_path / "out", env=env)
    assert result.returncode == 1 and "no compiler at" in result.stderr and "Building from source" in result.stderr


def test_builds_and_copies_the_seven_crates(tmp_path):
    module, env = make_checkout(tmp_path)
    out = tmp_path / "out" / "std"
    for _ in range(2):  # a second run overwrites the read-only copies of the first
        result = run(module.parent, out, env=env)  # the checkout's top folder: the script finds rattle/ in it
        assert result.returncode == 0, result.stderr
    log = (tmp_path / "bazel.log").read_text().splitlines()
    assert log[0] == "build --output_groups=code " + " ".join(f"//library/{c}" for c in LIBS)
    assert sorted(p.name for p in out.iterdir()) == sorted(f"{c}.{e}" for c in LIBS for e in EXTS)
    assert (out / "std.rts").read_text() == "std rto\n" and not (out / "std.rts").is_symlink()
    assert (out / "core.rti").read_text() == "core rti\n"
    assert f"export RATTLE={module}/build/rattle RATTLE_STD={out}" in result.stdout
    assert run("--check", out).returncode == 0


def test_collects_what_the_bootstrap_left(tmp_path):
    module, env = make_checkout(tmp_path)
    (module / "build" / "rattle").write_text('#!/bin/sh\n[ "$1 $2 $4" = "export --crate-name --output" ] && echo "$3 exports" > "$5"\n')
    stage = module / "build" / "stage5"
    stage.mkdir()
    for c in [*LIBS, "syntax"]:
        for e in ("interface", "codegen-interface", "bodies", "object"):
            (stage / f"{c}.{e}").write_text(f"{c} {e}")
    out = tmp_path / "out"
    result = run(module, out, env=env)
    assert result.returncode == 0, result.stderr
    assert sorted(p.name for p in out.iterdir()) == sorted(f"{c}.{e}" for c in LIBS for e in EXTS)
    texts = {e: (out / f"std.{e}").read_text().strip() for e in EXTS}
    assert texts == {"rti": "std interface", "rtc": "std codegen-interface", "rtb": "std bodies", "rts": "std object", "rtg": "std exports"}
    assert not (tmp_path / "bazel.log").exists()
    (stage / "heap.bodies").unlink()  # incomplete: built with Bazel instead
    assert run(module, tmp_path / "out2", env=env).returncode == 0 and (tmp_path / "bazel.log").exists()
