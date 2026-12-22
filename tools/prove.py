#!/usr/bin/env python3
"""Proves crates of rattle.toml that say `proved = true`, with the Rattle compiler and without Bazel. Opt-in: no other
tool runs this or needs it. docs/building.md has the set-up, and what a proof is worth.

    tools/prove.py --prepare RATTLE_CHECKOUT    once per compiler: prove Rattle's logic and standard library
    tools/prove.py                              prove every crate with `proved = true`
    tools/prove.py CRATE..                      prove these, with the proved crates below them
    tools/prove.py --trial CRATE [--only NAME]  while writing a proof: print the open goals, give no verdict
    tools/prove.py --check                      only check the manifest and the crates' folders; needs no compiler

A proved crate is a library (`kind = "lib"`) in Rattle, with contracts on its functions, `specs/` for the definitions
that they use and `proofs/`, all three optional: a crate without them is proved memory safe. It may depend on proved
crates only. The unproved crates that call it, such as a `pyext`, are built as before, and building proves nothing.

Each crate goes through the compiler's `interface`, `contracts`, `theorem` and `typing` steps with the options that
tools/rattle-build uses. Then a program that contains the crate and does nothing gets a verdict: that links the crate's
theorem with those of the standard library, which rules out what a library's theorem alone leaves open. No axiom is
allowed. Every run starts afresh in build/rattle/proved ($RATTLE_OUT/proved).

The compiler and its library are found as in tools/rattle-build ($RATTLE, $RATTLE_STD). The library proofs are in
--library, else $RATTLE_PROOFS, else build/rattle/library-proofs.
"""

import argparse
import importlib.machinery
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
from prove_library import LIBS, MALLOC, Library, ProofError, named_words, proof_files, spec_files  # noqa: E402
from rattle_manifest import ManifestError  # noqa: E402

VERDICT_CRATE = "pyttle_verdict"
VERDICT_SOURCE = "//! Nothing but the crate below. Its verdict links that crate's theorem.\n\n#[total]\nfn main() {}\n"


def _rattle_build():
    loader = importlib.machinery.SourceFileLoader("rattle_build", str(TOOLS / "rattle-build"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("rattle_build", loader))
    sys.modules["rattle_build"] = module
    loader.exec_module(module)
    return module


rb = sys.modules.get("rattle_build") or _rattle_build()


# ---- the manifest ----------------------------------------------------------------------------------------


def is_proved(workspace, crate):
    return workspace.spec(crate).get("proved", False) is True


def problems(workspace, crate):
    """Why the crate can't be proved as it is declared; empty if nothing is wrong."""
    spec, folder, found = workspace.spec(crate), workspace.folder(crate), []
    if not isinstance(spec.get("proved", False), bool):
        found.append(f"`proved = {spec['proved']!r}` is not true or false")
    elif not is_proved(workspace, crate):
        proved = [name for name in workspace.below(crate) if is_proved(workspace, name)]
        found.append("it does not say `proved = true` in rattle.toml" + (f" (below it, {', '.join(proved)} does)" if proved else ""))
        return found
    if workspace.kind(crate) != "lib":
        found.append(f"kind = \"{workspace.kind(crate)}\": only a `lib` can be proved. Foreign code calls into an extension, which "
                     f"no proof covers: put the code to prove in a library crate below it")
    for dep in workspace.deps(crate):
        if not is_proved(workspace, dep):
            found.append(f"it depends on `{dep}`, which is not proved, and a proof can rest on proved crates only")
    if workspace.csrc(crate):
        found.append("it has C sources (`csrc`), which no proof covers")
    if workspace.root_file(crate) is None:
        found.append(f"it has no {folder / 'src' / 'lib.rt'}")
    for part in ("specs", "proofs", "lemmas"):
        for path in sorted((folder / part).rglob("*")) if (folder / part).is_dir() else []:
            if path.is_file() and path.suffix != ".antt":
                found.append(f"{path} is no .antt file; {part}/ may hold nothing else")
    if (folder / "specs").is_dir() and not (folder / "specs" / "Lib.antt").is_file():
        found.append(f"{folder / 'specs'} has no Lib.antt, which has to name its other files")
    if (folder / "proofs").is_dir() and not (folder / "proofs" / "Lib.antt").is_file():
        found.append(f"{folder / 'proofs'} has no Lib.antt, which has to name its other files")
    return found


# ---- what the contracts say ------------------------------------------------------------------------------

MARKS = re.compile(r"^#!?\[(total|never_panics|unconfined|partial)\b[^\]]*\]")
CLAUSE = re.compile(r"\b(requires\*?|ensures\*?|total_if|panics_only_if|canceled|always|spec|ghost)\b[^{}]*$")


def promises(path):
    """(line, name, marks, clauses) of each `pub fn` of a source file. It reads the text, as a person would."""
    text = re.sub(r"[ \t]*// @rattle[ \t]*$", "", Path(path).read_text(), flags=re.M)
    code = re.sub(r"//[^\n]*", lambda m: " " * len(m.group()), text)
    found = []
    for m in re.finditer(r"\bpub\s+(?:const\s+|unsafe\s+|async\s+)*fn\s+(\w+)", code):
        marks, line = [], text.count("\n", 0, m.start())
        for above in reversed(text.split("\n")[:line]):
            if not above.strip().startswith(("#[", "//")):
                break
            mark = MARKS.match(above.strip())
            marks += [mark.group(1)] if mark else []
        clauses, index, start = [], m.end(), m.end()
        while index < len(code) and code[index] != ";":
            if code[index] == "{":
                clause = CLAUSE.search(code[start:index])
                if not clause:
                    break
                depth, end = 0, index
                while end < len(code):
                    depth += (code[end] == "{") - (code[end] == "}")
                    end += 1
                    if depth == 0:
                        break
                clauses.append(" ".join(text[start + clause.start() : end].split()))
                index = start = end
            else:
                index += 1
        found.append((line + 1, m.group(1), marks[::-1], clauses))
    return found


def report(workspace, crate, runner):
    """What was established, in words."""
    lines = [f"prove: {crate}: PROVED",
             "  Safe: no function of it has undefined behavior, if its arguments meet its `requires`."]
    promised, plain, requires = [], [], False
    for source in workspace.sources(crate):
        for line, name, marks, clauses in promises(source):
            said = [{"total": "total (does not panic, ends)", "never_panics": "does not panic"}[mark]
                    for mark in marks if mark in ("total", "never_panics")] + clauses
            requires = requires or any(clause.startswith("requires") for clause in clauses)
            if said:
                promised.append(f"    {name} ({runner.show(source)}:{line}): {'; '.join(said)}")
            else:
                plain.append(name)
    if promised:
        specs = workspace.folder(crate) / "specs"
        lines += ["  Contracts" + (f", stated with the definitions in {runner.show(specs)}:" if specs.is_dir() else ":"), *promised]
    if plain:
        lines.append(f"  Nothing but safety (may panic, run forever or give any result): {', '.join(plain)}")
    if requires:
        lines.append("  Caution: a `requires` is an assumption. An unproved crate that calls such a function has to meet it, unchecked.")
    lines += ["  Axioms: none.",
              "  Trusted: the compiler's front end, code generator and executable, and AnTT. The proof is about the code",
              "  that the front end made of the source, not about an extension module (docs/building.md, Proofs)."]
    return "\n".join(lines)


# ---- proving ---------------------------------------------------------------------------------------------


class Prover:
    def __init__(self, workspace, runner, library, out):
        self.ws, self.run, self.library, self.out = workspace, runner, library, Path(out) / "proved"
        self.contracted = set()

    def file(self, crate, extension):
        return self.out / f"{crate}.{extension}"

    def command(self, step, crate, output, *words, of=None):
        """Runs one step of the compiler, whose messages go to the terminal. Returns what it said. `of` is the crate
        that is being proved, if not `crate`."""
        argv = [str(word) for word in [self.library.rattle, step, "--crate-name", crate, "--output", output, *words]]
        argv = (rb.NICE if self.run.nice else []) + argv
        if self.run.dry_run:
            self.run.emit(" ".join(rb.shlex.quote(self.run.show(arg)) for arg in argv))
            return ""
        result = subprocess.run(argv, cwd=self.ws.root, env=dict(os.environ, **MALLOC), stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace")
        sys.stderr.write(result.stdout)
        if result.returncode != 0:
            raise ProofError(f"`{of or crate}` is NOT PROVED: the step `{step}` failed (status {result.returncode})")
        return result.stdout

    def common(self, which="logic"):
        return ["--threads", self.library.threads, *self.library.logic_words(which), "--checked-logic", self.library.file(which)]

    def interfaces(self, deps):
        words = self.library.interface_words(["core", "std"])
        for dep in deps:
            words += ["--interface", self.file(dep, "rti"), "--codegen-interface", self.file(dep, "rtc")]
        return words

    def contracts_below(self, crates):
        return self.library.contracts_words() + [word for crate in crates for word in ("--contracts", self.file(crate, "contracts"))]

    def contracts(self, crate):
        """The crate's interface, and what the proofs of other crates may assume about it."""
        if crate in self.contracted:
            return
        self.contracted.add(crate)
        deps, root = self.ws.deps(crate), self.ws.root_file(crate)
        self.command("interface", crate, self.file(crate, "rti"), "--codegen-output", self.file(crate, "rtc"),
                     *self.interfaces(deps), *rb.MACRO_LIMITS, root)
        self.command("contracts", crate, self.file(crate, "contracts"), "--library-crates", ",".join(LIBS), *self.common(),
                     *self.interfaces(deps), *self.contracts_below(self.ws.deps(crate)), *rb.MACRO_LIMITS,
                     *named_words("--antt", spec_files(self.ws.folder(crate))), "--untracked", root)

    def trial(self, crate, only=()):
        """Reports the open goals of one crate."""
        for dep in self.ws.below(crate):
            self.contracts(dep)
        folder, deps = self.ws.folder(crate), self.ws.deps(crate)
        records = [word for name in LIBS for word in ("--records", self.library.file(f"{name}.contracts.records"))]
        self.command("theorem", crate, self.file(crate, "trial"), "--trial", *(word for name in only for word in ("--only", name)),
                     *self.common(), *self.interfaces(deps), *self.contracts_below(deps), *records, *rb.MACRO_LIMITS,
                     *named_words("--spec", spec_files(folder)), *named_words("--antt", proof_files(folder)), "--untracked",
                     self.ws.root_file(crate))

    def theorem(self, crate):
        self.contracts(crate)
        deps = self.ws.deps(crate)
        self.command("theorem", crate, self.file(crate, "untyped"), *self.common(), *self.interfaces(deps), *self.contracts_below(deps),
                     "--contracts", self.file(crate, "contracts"), *rb.MACRO_LIMITS,
                     *named_words("--antt", proof_files(self.ws.folder(crate))), "--untracked", self.ws.root_file(crate))
        self.command("typing", crate, self.file(crate, "theorem"), *self.common(), *self.contracts_below(self.ws.order(crate)),
                     self.file(crate, "untyped"))

    def verdict(self, crate):
        """The verdict of a program that contains the crate."""
        order, name = self.ws.order(crate), VERDICT_CRATE
        source, program = self.out / name / f"{crate}.rt", self.file(f"{crate}.{name}", "verdict")
        self.run.write(source, VERDICT_SOURCE)
        interfaces = self.interfaces([crate])
        self.command("theorem", name, self.file(f"{crate}.{name}", "theorem"), *self.common(), *interfaces,
                     *self.contracts_below([crate]), *rb.MACRO_LIMITS, "--untracked", source, of=crate)
        said = self.command("verdict", name, program, *self.common("linux"), *(self.library.file(f"{lib}.theorem") for lib in LIBS),
                            *(self.file(each, "theorem") for each in order), self.file(f"{crate}.{name}", "theorem"), of=crate)
        listed = program.with_name(program.name + ".axioms")
        if listed.exists() or "conditional" in said:
            raise ProofError(f"`{crate}` is NOT PROVED: its verdict rests on axioms, and this tool allows none")

    def prepare(self):
        if not self.run.dry_run:
            shutil.rmtree(self.out, ignore_errors=True)
        self.run.mkdir(self.out)


def chosen(workspace, names):
    """The crates to prove, dependencies first."""
    if not names:
        names = [name for name in workspace.crates if workspace.crates[name].get("proved", False) is not False]
    order = []
    for name in names:
        for crate in [*(below for below in workspace.below(name) if is_proved(workspace, below)), name]:
            order += [crate] if crate not in order else []
    found = [f"`{crate}`: {problem}" for crate in order for problem in problems(workspace, crate)]
    if found:
        raise ProofError("nothing was proved:\n  " + "\n  ".join(found))
    return order


def check_toolchain(library, theorems):
    if not os.access(library.rattle, os.X_OK):
        raise ProofError(f"no compiler at {library.rattle}: proofs need the Rattle compiler; pass --rattle PATH or RATTLE=PATH")
    missing = [f"{crate}.{extension}" for crate in LIBS for extension in ("rti", "rtc") if not (library.std / f"{crate}.{extension}").is_file()]
    if missing:
        raise ProofError(f"no standard library at {library.std} ({missing[0]} is missing): make it with "
                         f"`sh tools/rattle-std.sh RATTLE_CHECKOUT DIR`, then pass --std DIR or RATTLE_STD=DIR")
    problem = library.problem(theorems) if theorems is not None else None
    if problem:
        raise ProofError(problem)


def main(argv=None):
    parser = argparse.ArgumentParser(description="prove the crates of rattle.toml that say `proved = true`")
    parser.add_argument("crates", nargs="*", help="proved crates (default: all of them)")
    parser.add_argument("--prepare", metavar="CHECKOUT", help="make the library proofs from this Rattle checkout, which is only read")
    parser.add_argument("--contracts-only", action="store_true", help="--prepare: skip the library's theorems; enough for --trial")
    parser.add_argument("--trial", action="store_true", help="print the open goals of the crates; gives no verdict")
    parser.add_argument("--only", action="append", default=[], metavar="NAME", help="--trial: only the functions whose names start so")
    parser.add_argument("--check", action="store_true", help="only check the manifest and the folders")
    parser.add_argument("--dry-run", action="store_true", help="print the commands for the crates instead of running them")
    parser.add_argument("--library", help="folder of the library proofs (default: $RATTLE_PROOFS, else build/rattle/library-proofs)")
    parser.add_argument("--rattle", help="the compiler (default: $RATTLE, else build/rattle/compiler/rattle)")
    parser.add_argument("--std", help="its compiled standard library (default: $RATTLE_STD, else build/rattle/std)")
    parser.add_argument("--threads", type=int, default=min(os.cpu_count() or 1, 12), help="threads per step (default: %(default)s); more need more memory")
    parser.add_argument("--no-nice", action="store_true", help="do not run commands under nice -n 15")
    args = parser.parse_args(argv)
    if args.contracts_only and not args.prepare:
        parser.error("--contracts-only goes with --prepare")
    if args.only and not args.trial:
        parser.error("--only goes with --trial")
    if args.prepare and (args.crates or args.trial or args.check or args.dry_run):
        parser.error("--prepare takes no crate and none of --trial, --check, --dry-run")
    try:
        workspace = rb.Workspace()
        out = rb.default_out(workspace.root)
        folder = args.library or os.environ.get("RATTLE_PROOFS") or out / "library-proofs"
        runner = rb.Runner(workspace.root, dry_run=args.dry_run, nice=not args.no_nice)
        library = Library(folder, Path(args.rattle or rb.default_rattle(workspace.root)).absolute(),
                          Path(args.std or rb.default_std(workspace.root)).absolute(), runner, args.threads)
        if args.prepare:
            check_toolchain(library, None)
            library.prepare(args.prepare, args.contracts_only)
            print(f"export RATTLE_PROOFS={library.folder}")
            return 0
        crates = chosen(workspace, args.crates)
        if not crates:
            print("prove: no crate says `proved = true`")
            return 0
        if args.check:
            print(f"prove: {', '.join(crates)}: declared correctly (nothing was proved)")
            return 0
        if not args.dry_run:
            check_toolchain(library, theorems=not args.trial)
        prover = Prover(workspace, runner, library, out)
        prover.prepare()
        for crate in crates:
            if args.trial:
                if crate in args.crates or not args.crates:
                    prover.trial(crate, args.only)
                    if not args.dry_run:
                        print(f"prove: {crate}: the trial left no goal open. Only a run without --trial gives a verdict.", flush=True)
                continue
            prover.theorem(crate)
            prover.verdict(crate)
            if not args.dry_run:
                print(report(workspace, crate, runner), flush=True)
        return 0
    except ManifestError as error:
        print(f"prove: error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
