"""tools/lint_rt.py: the corpus tests/tools/lint_cases/{good,bad}/*.rt and crate-level rules on temporary crates.

A corpus file starts with `// lint-case: profile=<p> [kind=<k>]`. In bad/ files every expected finding is marked on
its line with `//~ <rule> [<rule>..]`; the lint must report exactly those (line, rule) pairs. good/ files must
give no finding at all.
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CASES = Path(__file__).resolve().parent / "lint_cases"
sys.path.insert(0, str(ROOT / "tools"))
import lint_rt  # noqa: E402


def options(path):
    header = re.match(r"// lint-case:(.*)", path.read_text().split("\n", 1)[0])
    assert header, f"{path} has no `// lint-case:` header"
    return dict(item.split("=", 1) for item in header.group(1).split())


def findings(path):
    found = set()
    opts = options(path)
    for crate in lint_rt.crates_at(path, opts.get("profile", "base"), opts.get("kind", "lib")):
        found |= {(line, rule) for _, line, rule, _ in lint_rt.lint(crate)}
    return found


def expected(path):
    marked = set()
    for number, line in enumerate(path.read_text().split("\n"), 1):
        if "//~" in line:
            marked |= {(number, rule) for rule in line.split("//~", 1)[1].split()}
    return marked


@pytest.mark.parametrize("path", sorted((CASES / "bad").glob("*.rt")), ids=lambda p: p.name)
def test_bad_case_gives_exactly_the_marked_findings(path):
    marked = expected(path)
    assert marked, f"{path.name} marks no finding"
    assert {rule for _, rule in marked} <= set(lint_rt.RULES)
    got = findings(path)
    assert sorted(got - marked) == [] and sorted(marked - got) == [], f"unexpected {sorted(got - marked)}, missing {sorted(marked - got)}"


@pytest.mark.parametrize("path", sorted((CASES / "good").glob("*.rt")), ids=lambda p: p.name)
def test_good_case_is_clean(path):
    assert "//~" not in path.read_text()
    assert sorted(findings(path)) == []


def test_every_rule_is_exercised_by_the_corpus():
    marked = {rule for path in (CASES / "bad").glob("*.rt") for _, rule in expected(path)}
    crate_level = {"dialect", "reserved-name", "mod-file", "crate-size", "file-size", "fn-size", "test-mod"}  # tested below
    assert set(lint_rt.RULES) - crate_level <= marked


def run_lint(*args):
    return subprocess.run([sys.executable, ROOT / "tools" / "lint_rt.py", *map(str, args)], capture_output=True, text=True, cwd=ROOT)


def test_command_line_output_and_status():
    result = run_lint("--profile", "base", CASES / "bad" / "panic.rt")
    assert result.returncode == 1
    assert re.search(r"lint_cases/bad/panic\.rt:5: \[panic\] `unwrap\(\)` aborts the process", result.stdout)
    assert "finding" in result.stderr
    clean = run_lint("--profile", "base", CASES / "good" / "dispatch.rt")
    assert clean.returncode == 0 and clean.stdout == ""
    rules = run_lint("--rules").stdout
    assert "final-method" in rules and "test-mod" in rules
    assert "Not checked" in rules and "RefCell::borrow_mut" in rules and "integer `/` and `%`" in rules


def make_crate(root, name, files, kind="lib", extra=""):
    root.mkdir(parents=True, exist_ok=True)
    (root / "rattle.toml").write_text(f'[crates.{name}]\npath = "crates/{name}"\ndeps = []\nkind = "{kind}"\n{extra}')
    for relative, text in files.items():
        path = root / "crates" / name / "src" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root / "crates" / name


def lint_dir(path):
    return sorted((Path(file).relative_to(path).as_posix(), line, rule) for crate in lint_rt.crates_at(path)
                  for file, line, rule, _ in lint_rt.lint(crate))


ROOT_RT = "#![dialect(Rust)]\n"


def test_structure_rules(tmp_path):
    crate = make_crate(tmp_path, "core", {"lib.rt": "//! no dialect line\nmod heap;\nmod shapes;\n", "heap.rt": "",
                                          "shapes/mod.rt": "", "extra.rs": ""})
    rules = {(file, rule) for file, _, rule in lint_dir(crate)}
    assert ("src/lib.rt", "dialect") in rules and ("src/extra.rs", "dialect") in rules
    assert ("src/heap.rt", "reserved-name") in rules and ("src/lib.rt", "reserved-name") in rules
    assert ("src/shapes/mod.rt", "mod-file") in rules
    assert any(rule == "reserved-name" and file == "src" for file, _, rule in lint_dir(crate))  # the crate name


def test_the_flavor_file(tmp_path):
    choice = '#[cfg(feature = "abi3t")]\nmod abi3t;\n'
    crate = make_crate(tmp_path, "two", {"lib.rt": ROOT_RT + "mod flavor;\n", "flavor.rs": choice, "flavor/abi3t.rt": ROOT_RT})
    assert lint_dir(crate) == []
    crate = make_crate(tmp_path, "worse", {"lib.rt": ROOT_RT + "mod flavor;\nmod a;\n" + choice, "flavor.rs": choice,
                                           "flavor/abi3t.rt": "", "a/flavor.rs": choice})
    assert lint_dir(crate) == [("src/a/flavor.rs", 1, "dialect"), ("src/flavor/abi3t.rt", 1, "dialect"), ("src/lib.rt", 4, "forbidden")]


def test_size_rules(tmp_path):
    long_fn = "pub fn long() -> u32 {\n" + "    let x = 1;\n" * 200 + "    x\n}\n"
    filler = "".join(f"pub fn f{i}() -> u32 {{\n    {i}\n}}\n" for i in range(280))  # 840 lines
    files = {"lib.rt": ROOT_RT + "mod a;\nmod b;\nmod c;\nmod d;\nmod e;\nmod f;\nmod vectors_big;\n", "a.rt": long_fn, "b.rt": filler,
             "c.rt": filler[:3000], "d.rt": filler, "e.rt": filler + filler, "f.rt": filler,
             "vectors_big.rt": "pub const V: &[u32] = &[\n" + "    1,\n" * 900 + "];\n"}
    found = lint_dir(make_crate(tmp_path, "big", files))
    assert ("src/a.rt", 1, "fn-size") in found
    assert ("src/b.rt", 1, "file-size") in found and ("src/d.rt", 1, "file-size") in found
    assert not any(file == "src/vectors_big.rt" for file, _, _ in found)  # generated data is not counted
    assert ("src", 1, "crate-size") in found


def test_crate_size_counts_unit_tests_but_not_generated_files(tmp_path):
    filler = "// two lines of\n// padding\n" + "".join(f"fn f{i}() -> u32 {{\n    {i}\n}}\n" for i in range(266))  # 800 lines
    files = {"lib.rt": ROOT_RT, **{f"m{i}.rt": filler for i in range(4)}, "m4_tests.rt": filler,
             "api.rt": "// GENERATED by a tool\n" + filler}
    found = lint_dir(make_crate(tmp_path, "images", files))
    assert [rule for _, _, rule in found] == ["crate-size"]


def test_crate_size_reads_max_lines_from_the_manifest(tmp_path):
    filler = "// two lines of\n// padding\n" + "".join(f"fn f{i}() -> u32 {{\n    {i}\n}}\n" for i in range(266))  # 800 lines
    files = {"lib.rt": ROOT_RT, **{f"m{i}.rt": filler for i in range(6)}}  # 4801 lines
    messages = lambda path: [message for crate in lint_rt.crates_at(path) for _, _, rule, message in lint_rt.lint(crate)
                             if rule == "crate-size"]
    assert messages(make_crate(tmp_path / "a", "images", files, extra="max_lines = 6000\n")) == []
    assert messages(make_crate(tmp_path / "b", "images", files, extra="max_lines = 4800  # one short\n")) == [
        "4801 lines; the limit is 4800 (rattle.toml `max_lines`): split the crate, or raise `max_lines` in rattle.toml with a reason"]
    assert messages(make_crate(tmp_path / "c", "images", files)) == [
        "4801 lines; the limit is 4000 (the default): split the crate, or raise `max_lines` in rattle.toml with a reason"]
    assert messages(make_crate(tmp_path / "d", "images", {"lib.rt": ROOT_RT}, extra='max_lines = "big"\n')) == [
        "`max_lines = 'big'` in rattle.toml is not a positive integer"]
    for bad in ("0", "-5", "true", "12.5"):
        assert messages(make_crate(tmp_path / f"d{bad}", "images", {"lib.rt": ROOT_RT}, extra=f"max_lines = {bad}\n")) == [
            f"`max_lines = {bad.replace('true', 'True')}` in rattle.toml is not a positive integer"]
    assert messages(make_crate(tmp_path / "f", "images", files, extra="max_lines = 4000\n")) == [
        "4801 lines; the limit is 4000 (rattle.toml `max_lines`): split the crate, or raise `max_lines` in rattle.toml with a reason"]
    run = subprocess.run([sys.executable, ROOT / "tools" / "lint_rt.py", "crates"], capture_output=True, text=True,
                         cwd=make_crate(tmp_path / "e", "images", files, extra="max_lines = 5000\n").parents[1])
    assert run.returncode == 0 and run.stdout == "", run.stdout


def test_the_real_manifest_gives_pyttle_its_limit():
    (crate,) = lint_rt.crates_at(ROOT / "crates" / "pyttle")
    assert crate.max_lines == 6000
    (crate,) = lint_rt.crates_at(ROOT / "crates" / "pyttle_ffi")
    assert crate.max_lines == lint_rt.MAX_CRATE == 4000


def test_the_linter_modules_respect_the_file_limit_and_load_by_path(tmp_path):
    modules = sorted((ROOT / "tools").glob("lint_rt*.py"))
    assert len(modules) >= 2
    for path in modules:
        assert len(path.read_text().splitlines()) <= lint_rt.MAX_FILE, path.name
    # tools/pyext.py loads lint_rt by file path, from any working directory
    code = ("import importlib.machinery as m, importlib.util as u, sys; l = m.SourceFileLoader('lint_rt', sys.argv[1]); "
            "mod = u.module_from_spec(u.spec_from_loader('lint_rt', l)); l.exec_module(mod); print(mod.mask('a // b')[0].rstrip())")
    run = subprocess.run([sys.executable, "-c", code, ROOT / "tools" / "lint_rt.py"], capture_output=True, text=True, cwd=tmp_path)
    assert run.returncode == 0 and run.stdout == "a\n", run.stderr


def test_test_crates_and_test_modules_are_test_code(tmp_path):
    body = ROOT_RT + "#[cfg(test)]\nmod checks;\npub fn ok() {}\n"
    crate = make_crate(tmp_path, "shapes", {"lib.rt": body, "checks.rt": "fn t() { None::<u32>.unwrap(); }\n",
                                            "seq_tests.rt": "fn t() { assert!(true); }\n"})
    assert lint_dir(crate) == []
    crate = make_crate(tmp_path, "shapes_tests", {"lib.rt": ROOT_RT + "fn t() { assert!(1 + 1 == 2); }\n"})
    assert lint_dir(crate) == []


def test_a_tests_file_must_be_declared_under_cfg_test(tmp_path):
    """A `*_tests.rt` file is test code by its name, so a plain `mod x_tests;` would build unlinted code."""
    checks = "fn t() { None::<u32>.unwrap(); }\n"
    body = ROOT_RT + "pub mod sneaky_tests;\n#[cfg(test)]\nmod seq_tests;\nmod inner {\n    mod deep_tests;\n}\n"
    crate = make_crate(tmp_path / "a", "shapes", {"lib.rt": body, "sneaky_tests.rt": checks, "seq_tests.rt": checks,
                                                  "inner/deep_tests.rt": checks, "inner.rt": ""})
    assert lint_dir(crate) == [("src/lib.rt", 2, "test-mod"), ("src/lib.rt", 6, "test-mod")]
    nested = ROOT_RT + "#[cfg(test)]\nmod tests {\n    mod a_tests;\n}\n"
    assert lint_dir(make_crate(tmp_path / "b", "images", {"lib.rt": nested, "tests/a_tests.rt": checks})) == []
    assert lint_dir(make_crate(tmp_path / "c", "shapes_tests", {"lib.rt": ROOT_RT + "mod b_tests;\n", "b_tests.rt": checks})) == []
    # `tests.rt` is test code by its name too
    plain = ROOT_RT + "pub mod tests;\n"
    assert lint_dir(make_crate(tmp_path / "d", "shapes", {"lib.rt": plain, "tests.rt": checks})) == [("src/lib.rt", 2, "test-mod")]
    guarded = ROOT_RT + "#[cfg(test)]\nmod tests;\n"
    assert lint_dir(make_crate(tmp_path / "e", "shapes", {"lib.rt": guarded, "tests.rt": checks})) == []


def test_kind_and_profile_come_from_the_manifest_and_name(tmp_path):
    allocator = ROOT_RT + "#[global_allocator]\nstatic A: std::alloc::System = std::alloc::System;\nfn main() {}\n"
    assert lint_dir(make_crate(tmp_path / "a", "tool_cli", {"main.rt": allocator}, kind="bin")) == []
    assert lint_dir(make_crate(tmp_path / "b", "shapes", {"lib.rt": allocator})) == [("src/lib.rt", 2, "allocator")]
    unsafe = ROOT_RT + "pub fn f(p: *const u8) -> u8 {\n    // SAFETY: the caller passes a valid pointer.\n    unsafe { *p }\n}\n"
    assert lint_dir(make_crate(tmp_path / "c", "pyfoo", {"lib.rt": unsafe}, kind="pyext")) == []
    assert lint_dir(make_crate(tmp_path / "d", "greeter", {"lib.rt": unsafe}, kind="pyext")) == []
    assert lint_dir(make_crate(tmp_path / "e", "images", {"lib.rt": unsafe})) == [("src/lib.rt", 4, "unsafe")]


def test_the_real_tree_is_clean():
    result = run_lint("crates", "examples")
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(r"lint_rt: \d+ crates, 0 findings", result.stderr)


def test_a_crate_is_named_by_its_manifest_path(tmp_path):
    """`crates/shapes/cli` with the entry `shapes_cli` is that crate (kind bin), also when linting `crates`."""
    allocator = ROOT_RT + "#[global_allocator]\nstatic A: std::alloc::System = std::alloc::System;\nfn main() {}\n"
    (tmp_path / "rattle.toml").write_text('[crates.shapes]\npath = "crates/shapes"\ndeps = []\n\n'
                                          '[crates.shapes_cli]\npath = "crates/shapes/cli"\ndeps = ["shapes"]\nkind = "bin"\n')
    for relative, text in {"shapes/src/lib.rt": ROOT_RT, "shapes/cli/src/main.rt": allocator}.items():
        (tmp_path / "crates" / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "crates" / relative).write_text(text)
    crates = {crate.name: crate for crate in lint_rt.crates_at(tmp_path / "crates")}
    assert sorted(crates) == ["shapes", "shapes_cli"] and crates["shapes_cli"].kind == "bin"
    assert lint_rt.lint(crates["shapes_cli"]) == []
    (cli,) = lint_rt.crates_at(tmp_path / "crates" / "shapes" / "cli")
    assert (cli.name, cli.kind) == ("shapes_cli", "bin")
