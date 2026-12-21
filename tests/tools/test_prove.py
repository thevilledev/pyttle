"""tools/prove.py: the manifest rules, the order of the steps, its messages and its caches, with a stand-in compiler that
only writes its output files. The last tests prove and refuse for real, if $RATTLE, $RATTLE_STD and $RATTLE_PROOFS name a
compiler, its library and the library proofs of `tools/prove.py --prepare`."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "proofs"
sys.path.insert(0, str(ROOT / "tools"))
import prove  # noqa: E402
import prove_library  # noqa: E402

LIBS = prove_library.LIBS
FAKE_RATTLE = """\
#!{python}
# Stand-in compiler: writes what it is asked for and logs its arguments. FAIL is a step, or STEP:CRATE, that fails.
import os, sys
from pathlib import Path
args = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(" ".join(args) + "\\n")
crate = args[args.index("--crate-name") + 1]
if os.environ.get("FAIL") in (args[0], args[0] + ":" + crate):
    print("error: a goal is open")
    sys.exit(1)
if args[0] == "logic":
    Path(args[args.index("--output") + 1]).mkdir(exist_ok=True)
else:
    for flag in ("--output", "--codegen-output"):
        if flag in args:
            Path(args[args.index(flag) + 1]).write_text("fake " + args[0])
if args[0] == "verdict" and os.environ.get("AXIOMS"):
    Path(args[args.index("--output") + 1] + ".axioms").write_text("an axiom")
"""


def run(root, *args, **env):
    clean = {key: value for key, value in os.environ.items() if key not in ("RATTLE", "RATTLE_STD", "RATTLE_PROOFS", "RATTLE_OUT")}
    result = subprocess.run([sys.executable, str(ROOT / "tools" / "prove.py"), *map(str, args)], cwd=root, capture_output=True,
                            text=True, env=dict(clean, **{key: str(value) for key, value in env.items()}), timeout=1800)
    assert "Traceback" not in result.stderr, result.stderr
    return result


@pytest.fixture()
def ws(tmp_path):
    return Path(shutil.copytree(FIXTURES, tmp_path / "ws"))


@pytest.fixture()
def fake(tmp_path):
    """The environment of a stand-in compiler, and a function that gives the steps it was asked for."""
    log = tmp_path / "log"
    rattle = tmp_path / "rattle"
    rattle.write_text(FAKE_RATTLE.format(python=sys.executable, log=str(log)))
    rattle.chmod(0o755)
    std = tmp_path / "std"
    std.mkdir()
    for crate in LIBS:
        for extension in ("rti", "rtc"):
            (std / f"{crate}.{extension}").write_text(crate)

    def steps():
        lines = [line.split() for line in log.read_text().splitlines()] if log.exists() else []
        log.write_text("")
        return [(words[0], words[words.index("--crate-name") + 1], words) for words in lines]

    return {"RATTLE": rattle, "RATTLE_STD": std, "RATTLE_PROOFS": tmp_path / "library"}, steps


def ready(env):
    """Pretends that the library proofs of the stand-in compiler were made."""
    library = prove_library.Library(env["RATTLE_PROOFS"], env["RATTLE"], env["RATTLE_STD"], None, 1)
    library.folder.mkdir()
    for name in ["logic", "linux", *(f"{crate}.{step}" for crate in LIBS for step in ("contracts", "theorem"))]:
        library.file(name).write_text("")
        library.file(name + ".key").write_text("made\n")
    for name in ("logic", "linux"):
        library.file(name + ".hashes").write_text("std 00 Lib.antt\n")
    library.file("compiler.key").write_text(library.compiler_key() + "\n")
    return library


def edit(path, old, new):
    text = path.read_text()
    assert old in text, f"{path} has no {old!r}"
    path.write_text(text.replace(old, new))


# ---- the manifest and the folders


def test_this_repository_is_declared_correctly():
    result = run(ROOT, "--check")
    assert result.returncode == 0, result.stderr


def test_check_needs_no_compiler_and_a_workspace_without_proofs_is_fine(ws):
    result = run(ws, "--check")
    assert result.returncode == 0 and "small, above: declared correctly (nothing was proved)" in result.stdout
    (ws / "rattle.toml").write_text('[crates.plain]\npath = "crates/small"\n')
    result = run(ws)
    assert result.returncode == 0 and "no crate says `proved = true`" in result.stdout


@pytest.mark.parametrize("old, new, message", [
    ('path = "crates/small"\nproved = true', 'path = "crates/small"', "`above`: it depends on `small`, which is not proved"),
    ('path = "crates/small"\nproved = true', 'path = "crates/small"\nproved = "yes"', "`proved = 'yes'` is not true or false"),
    ('path = "crates/small"\n', 'path = "crates/small"\nkind = "pyext"\n', "only a `lib` can be proved. Foreign code calls into an extension"),
    ('path = "crates/small"\n', 'path = "crates/small"\ncsrc = ["x.c"]\n', "it has C sources"),
    ('path = "crates/small"\n', 'path = "crates/nosuch"\n', "crates/nosuch/src/lib.rt"),
])
def test_wrong_declarations_are_refused_before_anything_runs(ws, fake, old, new, message):
    edit(ws / "rattle.toml", old, new)
    for result in run(ws, "--check", "above", "small"), run(ws, "above", "small", **fake[0]):
        assert result.returncode == 1 and message in result.stderr and "nothing was proved" in result.stderr
    assert fake[1]() == []


def test_other_files_in_proofs_are_refused(ws):
    (ws / "crates/small/proofs/helper.py").write_text("")
    (ws / "crates/small/specs/Lib.antt").rename(ws / "crates/small/specs/Other.antt")
    result = run(ws, "--check")
    assert result.returncode == 1 and "helper.py is no .antt file" in result.stderr and "specs has no Lib.antt" in result.stderr


def test_an_unproved_crate_names_the_proved_ones_below_it(ws):
    result = run(ws, "glue")
    assert result.returncode == 1 and "`glue`: it does not say `proved = true` in rattle.toml (below it, small, above does)" in result.stderr


# ---- the set-up


def test_what_is_missing_is_named(ws, fake, tmp_path):
    env, steps = fake
    result = run(ws)
    assert result.returncode == 1 and "proofs need the Rattle compiler; pass --rattle PATH or RATTLE=PATH" in result.stderr
    result = run(ws, RATTLE=env["RATTLE"], RATTLE_STD=tmp_path)
    assert result.returncode == 1 and "tools/rattle-std.sh" in result.stderr
    result = run(ws, **env)
    assert result.returncode == 1 and "no library proofs at" in result.stderr and "tools/prove.py --prepare RATTLE_CHECKOUT" in result.stderr
    ready(env)
    (env["RATTLE_PROOFS"] / "std.theorem.key").unlink()
    result = run(ws, **env)
    assert result.returncode == 1 and "std.theorem is missing" in result.stderr
    assert run(ws, "--trial", **env).returncode == 0  # a trial needs the contracts only
    (env["RATTLE_STD"] / "core.rti").write_text("another build")
    result = run(ws, "--trial", **env)
    assert result.returncode == 1 and "belong to another compiler or standard library" in result.stderr


def checkout(path):
    """The parts of a Rattle checkout that --prepare reads, in small."""
    rattle = path / "rattle"
    (rattle / "bazel").mkdir(parents=True)
    (rattle / "bazel" / "proofs.bzl").write_text("")
    build = 'load(":x.bzl", "logic")\n'
    logics = {"compiler_logic": {"//antt:std": "std", "//logic/meaning": "Meaning"}, "stated_logic": {"//logic/linux/table": "RattleCallTable"},
              "logic": {"//logic/more": "More"}, "linux_logic": {"//logic/host": "Host"}}
    for name, libraries in logics.items():
        build += f'logic(\n    name = "{name}",\n    libraries = {libraries!r},\n    visibility = LATER,\n)\n'
    (rattle / "bazel" / "BUILD.bazel").write_text(build)
    (rattle / "antt").mkdir()
    (rattle / "antt" / "BUILD.bazel").write_text('antt_own_library(name = "std", folder = "lib")\n')
    for folder in ("antt/lib", "rattle/logic/meaning", "rattle/logic/more", "rattle/logic/host"):
        (path / folder / "src" / "Deep").mkdir(parents=True)
        (path / folder / "src" / "Lib.antt").write_text(f"-- {folder}")
        (path / folder / "src" / "Deep" / "More.antt").write_text("")
        (path / folder / "src" / "README.md").write_text("not a module")
    model = path / "x86-model" / "x86" / "antt" / "X86" / "Base"
    model.mkdir(parents=True)
    body = "from X86.Base use y\n"
    (model / "Bits.antt").write_text("-- Copyright 2026 X\n-- SPDX-License-Identifier: X\n" + body)
    (rattle / "logic" / "linux" / "table").mkdir(parents=True)
    lock = f"{hashlib.sha256(body.encode()).hexdigest()}  x86/antt/X86/Base/Bits.antt\n"
    (rattle / "logic" / "linux" / "table" / "model.lock").write_text(lock)
    for crate in LIBS:
        folder = rattle / "library" / crate
        for part in ("src", "specs", "proofs"):
            (folder / part).mkdir(parents=True)
            (folder / part / ("lib.rt" if part == "src" else "Lib.antt")).write_text(crate)
        extra = "uses_core = False" if crate == "core" else 'deps = ["//library/os"]' if crate == "access" else ""
        (folder / "BUILD.bazel").write_text(f'rattle_library(name = "{crate}", needs_type_depth = 2, unproved = ["x-y"], sliced = True, {extra})\n')
    return path


def test_prepare_runs_each_step_once_and_again_after_a_change(ws, fake, tmp_path):
    env, steps = fake
    upstream = checkout(tmp_path / "upstream")
    before = sorted((path, path.stat().st_mtime_ns) for path in upstream.rglob("*"))
    result = run(ws, "--prepare", upstream, **env)
    assert result.returncode == 0, result.stderr
    assert result.stdout.endswith(f"export RATTLE_PROOFS={env['RATTLE_PROOFS']}\n")
    found = steps()
    assert [(step, crate) for step, crate, _ in found] == [("logic", "logic")] * 2 + [
        (step, crate) for step in ("contracts", "theorem") for crate in LIBS]
    assert sorted((path, path.stat().st_mtime_ns) for path in upstream.rglob("*")) == before, "the checkout was changed"

    library = env["RATTLE_PROOFS"]
    assert [line.split()[0] for line in (library / "logic.hashes").read_text().splitlines()] == ["std", "Meaning", "RattleCallTable", "More"]
    assert (library / "linux.hashes").read_text().splitlines()[-1].split()[2:] == ["Deep/More.antt", "Lib.antt"]
    assert (library / "sources/RattleCallTable/src/Base/Bits.antt").read_text() == "from RattleCallTable.Base use y\n"
    assert (library / "sources/RattleCallTable/src/Lib.antt").read_text() == "pub mod Base\n"
    access = next(words for step, crate, words in found if (step, crate) == ("theorem", "access"))
    assert "--library-crates access" in " ".join(access) and "--max-type-depth 2 " in " ".join(access)
    assert [Path(access[i + 1]).name for i, word in enumerate(access) if word == "--contracts"] == ["core.contracts", "os.contracts", "access.contracts"]
    assert "--unproved-module x-y" in " ".join(access) and access[-1].endswith("library/access/src/lib.rt")

    assert run(ws, "--prepare", upstream, **env).returncode == 0 and steps() == []
    (upstream / "rattle/library/access/proofs/Lib.antt").write_text("another proof")
    assert run(ws, "--prepare", upstream, **env).returncode == 0
    assert [(step, crate) for step, crate, _ in steps()] == [("theorem", "access")]
    (upstream / "rattle/library/os/specs/Lib.antt").write_text("another spec")
    result = run(ws, "--prepare", upstream, FAIL="contracts:access", **env)
    assert result.returncode == 1 and "the step access.contracts failed" in result.stderr
    assert not (library / "access.contracts").exists(), "a failed step left its old result"
    (library / "access.contracts").write_text("")
    (library / "access.contracts.key").write_text("x")
    assert "are unfinished" in run(ws, **env).stderr
    assert run(ws, "--prepare", upstream, **env).returncode == 0
    assert ("contracts", "access") in [(step, crate) for step, crate, _ in steps()]


def test_prepare_refuses_what_is_no_checkout_and_a_changed_model(ws, fake, tmp_path):
    result = run(ws, "--prepare", tmp_path, **fake[0])
    assert result.returncode == 1 and "is no Rattle checkout" in result.stderr
    upstream = checkout(tmp_path / "upstream")
    edit(upstream / "x86-model/x86/antt/X86/Base/Bits.antt", "use y", "use z")
    result = run(ws, "--prepare", upstream, **fake[0])
    assert result.returncode == 1 and "differs from rattle/logic/linux/table/model.lock" in result.stderr


def test_prepare_with_contracts_only(ws, fake, tmp_path):
    env, steps = fake
    assert run(ws, "--prepare", checkout(tmp_path / "upstream"), "--contracts-only", **env).returncode == 0
    assert {step for step, _, _ in steps()} == {"logic", "contracts"}
    assert run(ws, "--trial", **env).returncode == 0
    assert "linux is missing" in run(ws, **env).stderr
    # with everything there, it keeps the theorems that are still current, and forgets the others
    upstream = tmp_path / "upstream"
    assert run(ws, "--prepare", upstream, **env).returncode == 0
    assert run(ws, "--prepare", upstream, "--contracts-only", **env).returncode == run(ws, **env).returncode == 0
    (upstream / "rattle/library/os/specs/Lib.antt").write_text("another spec")
    assert run(ws, "--prepare", upstream, "--contracts-only", **env).returncode == 0
    assert "os.theorem is missing" in run(ws, **env).stderr


# ---- the steps for a crate


def test_the_steps_and_the_report(ws, fake):
    env, steps = fake
    ready(env)
    result = run(ws, "above", **env)
    assert result.returncode == 0, result.stderr
    found = steps()
    one = ["interface", "contracts", "theorem", "typing", "theorem", "verdict"]
    assert [step for step, _, _ in found] == one * 2, "the crate below comes first"
    assert [crate for _, crate, _ in found[6:]] == ["above"] * 4 + ["pyttle_verdict"] * 2
    for step, crate, words in found:
        assert "--unproved" not in words and "--axiom" not in words
        assert ("--max-macro-depth" in words) == (step in ("interface", "contracts", "theorem")), "not the limits of tools/rattle-build"
    linked = [Path(word).name for word in found[-1][2] if word.endswith(".theorem")]
    assert linked == [f"{crate}.theorem" for crate in LIBS] + ["small.theorem", "above.theorem", "above.pyttle_verdict.theorem"]
    assert "small: PROVED" in result.stdout and "above: PROVED" in result.stdout and "Axioms: none." in result.stdout
    assert "larger (crates/small/src/lib.rt:6): total (does not panic, ends); ensures { result ≡ specs.larger x y }" in result.stdout
    assert "Nothing but safety (may panic, run forever or give any result): after" in result.stdout
    assert "Caution" not in result.stdout


@pytest.mark.parametrize("step", ["contracts", "theorem", "typing", "verdict"])
def test_a_failing_step_is_no_proof(ws, fake, step):
    ready(fake[0])
    result = run(ws, "small", FAIL=step, **fake[0])
    assert result.returncode == 1 and "error: a goal is open" in result.stderr
    assert f"`small` is NOT PROVED: the step `{step}` failed" in result.stderr and ": PROVED" not in result.stdout


def test_a_verdict_with_axioms_is_no_proof(ws, fake):
    ready(fake[0])
    result = run(ws, "small", AXIOMS="1", **fake[0])
    assert result.returncode == 1 and "its verdict rests on axioms" in result.stderr and ": PROVED" not in result.stdout


def test_a_trial_gives_no_verdict(ws, fake):
    env, steps = fake
    ready(env)
    result = run(ws, "--trial", "above", "--only", "larg", **env)
    assert result.returncode == 0 and "gives a verdict" in result.stdout and "PROVED" not in result.stdout
    found = steps()
    assert [(step, crate) for step, crate, _ in found] == [("interface", "small"), ("contracts", "small"), ("theorem", "above")]
    assert "--trial --only larg" in " ".join(found[-1][2])


def test_dry_run_is_a_shell_script(ws):
    result = run(ws, "--dry-run")
    assert result.returncode == 0 and subprocess.run(["bash", "-n"], input=result.stdout, text=True).returncode == 0
    assert not (ws / "build").exists()


def test_reading_promises(tmp_path):
    source = tmp_path / "lib.rt"
    source.write_text("""\
/// Text about pub fn nothing.
#[inline]
#[never_panics] // @rattle
pub fn first(xs: &[u8]) -> Option<u8>
    requires { length xs.now < 9 } // @rattle
    ensures hit { (i : ℕ) → { a : ℕ } → P i } // @rattle
{
    if xs.is_empty() { None } else { Some(xs[0]) }
}

impl Thing {
    pub fn plain(&self) -> u8 { self.0 }
}
""")
    assert prove.promises(source) == [
        (4, "first", ["never_panics"], ["requires { length xs.now < 9 }", "ensures hit { (i : ℕ) → { a : ℕ } → P i }"]),
        (12, "plain", [], []),
    ]


def test_contracts_are_no_lint_findings_in_a_proved_crate_alone(ws):
    lint = [sys.executable, str(ROOT / "tools" / "lint_rt.py"), "crates"]
    result = subprocess.run(lint, cwd=ws, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout
    edit(ws / "crates/small/src/lib.rt", "numbers[index] + 1", "numbers.first().unwrap() + 1")
    edit(ws / "rattle.toml", 'deps = ["small"]\nproved = true', 'deps = ["small"]')
    result = subprocess.run(lint, cwd=ws, capture_output=True, text=True)
    found = [line.split(": ", 1) for line in result.stdout.splitlines()]
    assert [(where.split("/")[1], text.split("]")[0]) for where, text in found] == [
        ("above", "[reserved-word"), ("above", "[reserved-word"), ("small", "[panic")]


# ---- with the prover


@pytest.fixture()
def prover():
    env = {name: os.environ.get(name) for name in ("RATTLE", "RATTLE_STD", "RATTLE_PROOFS")}
    if not all(env.values()):
        pytest.skip("no prover ($RATTLE, $RATTLE_STD, $RATTLE_PROOFS)")
    return env


def test_every_proved_crate_of_this_repository(prover, tmp_path):
    result = run(ROOT, RATTLE_OUT=tmp_path, **prover)
    assert result.returncode == 0, result.stderr


def test_real_proofs(ws, prover):
    result = run(ws, **prover)
    assert result.returncode == 0, result.stderr
    assert "small: PROVED" in result.stdout and "above: PROVED" in result.stdout


def test_the_proved_crates_still_build_without_proofs(ws, prover):
    """The same sources, contracts included, on both backends."""
    env = {key: value for key, value in os.environ.items() if key not in ("RATTLE_OUT", "SHADOW_TARGET_DIR")}
    result = subprocess.run([sys.executable, ROOT / "tools" / "rattle-build", "glue"], cwd=ws, capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stderr
    outputs = [subprocess.run([ws / "build/rattle/bin/glue"], capture_output=True, text=True).stdout,
               subprocess.run([sys.executable, ROOT / "tools" / "shadow.py", "run", "glue"], cwd=ws, capture_output=True, text=True, env=env).stdout]
    assert outputs == ["9 3\n"] * 2


BROKEN = {
    "wrong code": ("small", "src/lib.rt", "if x < y { y } else { x }", "if x < y { x } else { y }", "goal returns"),
    "a promise that is false": ("small", "specs/Lib.antt", "cond (ltb x y) y x", "cond (ltb x y) x y", "goal returns"),
    "a panic in total code": ("small", "src/lib.rt", "if x < y { y } else { x }", "if x < y { y } else { x + 0 / y }", "-allowed"),
    "a loop that may not end": ("small", "src/lib.rt", "    if x < y { y } else { x }", "    loop { if x < y { return y; } }", "NOT PROVED"),
    "undefined behavior": ("small", "src/lib.rt", "numbers[index] + 1", "unsafe { *numbers.as_ptr().add(index) }", "read"),
    "an axiom": ("small", "proofs/Lib.antt", "\npub from", "\nfrom Prim.Axiom use Lem, lem\npub classical : Lem {0}\nclassical = lem\n\npub from", "axiom"),
    "a hole": ("small", "proofs/Lib.antt", "\npub from", "\nfrom RattleGenerated.Prelude use ⊥\npub wrong : ⊥\nwrong = ?later\n\npub from", "hole"),
    "a library module that Rattle leaves unproved": (
        "small", "src/lib.rt", "    numbers[index] + 1\n}", "    numbers[index] + 1\n}\n\npub fn known(error: Box<dyn std::error::Error>) -> bool {\n"
        "    error.downcast_ref::<std::fmt::Error>().is_some()\n}", "which its crate's theorem leaves out"),
}


@pytest.mark.parametrize("why", BROKEN)
def test_what_is_refused(ws, prover, why):
    crate, path, old, new, message = BROKEN[why]
    edit(ws / "crates" / crate / path, old, new)
    result = run(ws, crate, **prover)
    assert result.returncode == 1 and f"`{crate}` is NOT PROVED" in result.stderr and message in result.stderr, result.stderr
    assert ": PROVED" not in result.stdout
