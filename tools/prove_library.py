"""The proofs that every crate's proof rests on: Rattle's logic, and the contracts and theorems of its standard library.

`tools/prove.py --prepare CHECKOUT` makes them once per compiler, from the sources in a Rattle checkout, which it only
reads. It runs the steps that Rattle's Bazel rules run (rattle/bazel/proofs.bzl), with the options that the checkout's
own BUILD files give, so it needs no Bazel. The folder it writes ($RATTLE_PROOFS):

    sources/NAME/src             a copy of the logic's libraries, which every later step reads
    logic.hashes, linux.hashes   their list with a hash of each; the compiler refuses a logic that isn't its own
    logic, linux                 the checked logic, and the same with the proofs about Linux that a verdict needs
    CRATE.contracts*             what the proofs of other crates may assume about a library crate
    CRATE.theorem                the library crate's proof, which a verdict links
    *.key                        what each result was made from

A step whose key is unchanged is skipped. Any other starts without its old result and without antt's old cache, since
antt trusts its caches (rattle/docs/THREAT_MODEL.md, "Known holes").
"""

import ast
import fcntl
import hashlib
import os
import re
import shutil
import struct
import subprocess
import time
from pathlib import Path

from rattle_manifest import ManifestError

LIBS = ["core", "os", "access", "heap", "global", "alloc", "std"]
# The logics of rattle/bazel/BUILD.bazel, each on top of the one before it.
LOGICS = ["compiler_logic", "stated_logic", "logic", "linux_logic"]
# rattle/bazel/malloc.bzl: only for speed.
MALLOC = {"GLIBC_TUNABLES": "glibc.malloc.top_pad=67108864:glibc.malloc.hugetlb=1:glibc.malloc.tcache_count=1000"}
CORE_THEOREM_MB = 8500  # measured: 8.0 GB, with 4 threads


class ProofError(ManifestError):
    pass


def below(name, deps):
    """The library crates under `name`, each after its own dependencies."""
    placed = []
    for dep in deps[name]:
        placed += [crate for crate in [*below(dep, deps), dep] if crate not in placed]
    return placed


def antt_files(folder, part):
    """The .antt files of a crate's specs/, lemmas/ or proofs/, in a fixed order."""
    return sorted(path for path in (Path(folder) / part).rglob("*.antt")) if (Path(folder) / part).is_dir() else []


def spec_files(folder):
    """What a crate's contracts are stated with, as (name for the compiler, file): specs/, lemmas/, and the proofs
    that give the members of its impls."""
    folder = Path(folder)
    named = [(str(path.relative_to(folder / "specs")), path) for path in antt_files(folder, "specs")]
    named += [(f"Lemmas/{path.relative_to(folder / 'lemmas')}", path) for path in antt_files(folder, "lemmas")]
    for path in antt_files(folder, "proofs"):
        relative = str(path.relative_to(folder))
        if relative == "proofs/Impls.antt" or relative.startswith("proofs/Impls/"):
            named.append((f"../{relative}", path))
    return named


def proof_files(folder):
    return [(str(path.relative_to(Path(folder) / "proofs")), path) for path in antt_files(folder, "proofs")]


def named_words(option, files):
    return [word for name, path in files for word in (option, f"{name}={path}")]


def digest(path):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def bazel_calls(path):
    """(rule, its attributes) for each rule call of a BUILD file, as far as they are literals."""
    try:
        tree = ast.parse(Path(path).read_text())
    except (OSError, SyntaxError) as error:
        raise ProofError(f"cannot read {path}: {error}")
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name):
            attributes = {}
            for keyword in node.value.keywords:
                try:
                    attributes[keyword.arg] = ast.literal_eval(keyword.value)
                except ValueError:
                    pass
            yield node.value.func.id, attributes


class Library:
    """A folder of library proofs, for one compiler and its compiled standard library."""

    def __init__(self, folder, rattle, std, runner, threads):
        self.folder, self.rattle, self.std, self.runner, self.threads = Path(folder).resolve(), Path(rattle), Path(std), runner, threads

    # ---- what a proof reads

    def file(self, name):
        return self.folder / name

    def key(self, name):
        path = self.file(name + ".key")
        return path.read_text().strip() if path.is_file() else ""

    def problem(self, theorems):
        """Why no crate can be proved with this folder, or None."""
        needed = ["logic", *(f"{crate}.contracts" for crate in LIBS)]
        needed += ["linux", *(f"{crate}.theorem" for crate in LIBS)] if theorems else []
        missing = [name for name in needed if not self.key(name) or not self.file(name).exists()]
        if missing:
            part = "" if theorems or not self.key("logic") else " --contracts-only"
            return (f"no library proofs at {self.folder} ({missing[0]} is missing): make them once with "
                    f"`python3 tools/prove.py --prepare RATTLE_CHECKOUT{part}`, and name another folder with RATTLE_PROOFS=DIR")
        if not self.key("compiler"):
            return (f"the library proofs at {self.folder} are unfinished: run `python3 tools/prove.py --prepare RATTLE_CHECKOUT` "
                    f"again, which goes on where it stopped")
        if self.key("compiler") != self.compiler_key():
            return (f"the library proofs at {self.folder} belong to another compiler or standard library than {self.rattle}: "
                    f"make them again with `python3 tools/prove.py --prepare RATTLE_CHECKOUT`")
        return None

    def compiler_key(self):
        """The compiler, and the interfaces of the compiled library that its users are compiled against."""
        files = [self.rattle, *(self.std / f"{crate}.{extension}" for crate in LIBS for extension in ("rti", "rtc"))]
        return hashlib.sha256("\n".join(digest(path) for path in files).encode()).hexdigest()

    def logic_words(self, which="logic"):
        """The options that name the logic; `which` is `linux` for a verdict."""
        words = ["--logic-hashes", self.file(which + ".hashes")]
        hashes = self.file(which + ".hashes")
        for line in hashes.read_text().splitlines() if hashes.is_file() else []:
            name = line.split(" ", 1)[0]
            words += ["--logic", f"{name}={self.file('sources') / name / 'src'}"]
        return words

    def interface_words(self, crates):
        words = []
        for crate in crates:
            words += ["--interface", self.std / f"{crate}.rti", "--codegen-interface", self.std / f"{crate}.rtc"]
        return words

    def contracts_words(self, crates=LIBS):
        return [word for crate in crates for word in ("--contracts", self.file(f"{crate}.contracts"))]

    # ---- making it

    def step(self, name, argv, key_parts, wanted=True):
        """Runs one step unless its result is current. `argv` writes the file or folder `name`. If the step isn't
        `wanted`, it only forgets a result that is no longer current."""
        options = [word for word in argv if isinstance(word, str) and "/" not in word]  # no paths, and not --threads' number
        key = hashlib.sha256("\n".join([self.compiler, name, *options, *key_parts]).encode()).hexdigest()
        if self.key(name) == key and self.file(name).exists():
            print(f"prove: {name}: up to date", flush=True)
            return
        self.file(name + ".key").unlink(missing_ok=True)
        if not wanted:
            return
        available = memory_available()
        if name == "core.theorem" and available and available < CORE_THEOREM_MB:
            print(f"prove: warning: this step takes about 8 GB of memory, and {available / 1024:.1f} GB are free", flush=True)
        for old in (name, name + ".cache"):
            remove(self.file(old))
        if name == "linux":  # antt's cache for the base, so that only the added library is checked
            shutil.copytree(self.file("logic"), self.file("linux"))
        print(f"prove: {name} ..", flush=True)
        started = time.monotonic()
        words = [str(word) for word in ((["nice", "-n", "15"] if self.runner.nice else []) + argv)]
        process = subprocess.Popen(words, cwd=self.folder, env=dict(os.environ, **MALLOC))
        _, status, usage = os.wait4(process.pid, 0)
        process.returncode = os.waitstatus_to_exitcode(status)
        if process.returncode != 0:
            hint = " (out of memory? close other programs, or pass --threads 2)" if process.returncode == -9 else ""
            raise ProofError(f"the step {name} failed with status {process.returncode}{hint}")
        remove(self.file(name + ".cache"))  # no later step reads it
        self.file(name + ".key").write_text(key + "\n")
        print(f"prove: {name}: {time.monotonic() - started:.0f} s, peak {usage.ru_maxrss / 1024**2:.1f} GB", flush=True)

    def prepare(self, checkout, contracts_only=False):
        checkout = Path(checkout).resolve()
        rattle = checkout if (checkout / "bazel" / "proofs.bzl").is_file() else checkout / "rattle"
        if not (rattle / "bazel" / "proofs.bzl").is_file():
            raise ProofError(f"{checkout} is no Rattle checkout: it has no rattle/bazel/proofs.bzl")
        self.folder.mkdir(parents=True, exist_ok=True)
        with open(self.file("lock"), "w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise ProofError(f"another --prepare is writing {self.folder}")
            self.compiler = self.compiler_key()
            self.file("compiler.key").unlink(missing_ok=True)  # until every result is current
            self.sources(rattle)
            base = [self.rattle, "logic", "--crate-name", "logic", "--threads", self.threads]
            for name in "logic", "linux":
                made_from = [digest(self.file(name + ".hashes")), *([self.key("logic")] if name == "linux" else [])]
                self.step(name, [*base, "--output", self.file(name), *self.logic_words(name)], made_from,
                          wanted=name == "logic" or not contracts_only)
            crates = library_crates(rattle)
            for crate in LIBS:
                self.contracts(rattle, crates, crate)
            for crate in LIBS:
                self.theorem(rattle, crates, crate, wanted=not contracts_only)
            self.file("compiler.key").write_text(self.compiler + "\n")

    def sources(self, rattle):
        """Copies the logic's libraries and writes the two lists of their hashes."""
        lines, counts = [], []
        copies = self.file("sources")
        remove(copies)
        for name in LOGICS:
            for library, label in logic_libraries(rattle, name):
                target = copies / library / "src"
                if label == "//logic/linux/table":
                    call_table(rattle, target)
                else:
                    shutil.copytree(label_folder(rattle, label) / "src", target, ignore=lambda folder, names: [
                        entry for entry in names if not entry.endswith(".antt") and not (Path(folder) / entry).is_dir()])
                lines.append(hash_line(library, target))
            counts.append(len(lines))
        write_if_changed(self.file("logic.hashes"), "\n".join(lines[: counts[-2]]) + "\n")
        write_if_changed(self.file("linux.hashes"), "\n".join(lines) + "\n")

    def library_words(self, crates, crate, step):
        deps = {name: spec["deps"] for name, spec in crates.items()}
        under = below(crate, deps)
        named = under + [crate] if step == "contracts" else [crate]
        words = [self.rattle, step, "--crate-name", crate, "--library-crates", ",".join(named), "--output", self.file(f"{crate}.{step}"),
                 "--threads", self.threads, *self.logic_words(), "--checked-logic", self.file("logic")]
        if crates[crate]["depth"] is not None:
            words += ["--max-type-depth", crates[crate]["depth"]]
        words += self.interface_words(deps[crate]) + self.contracts_words(under)
        return words, [self.key("logic"), str(crates[crate]), *(self.key(f"{name}.contracts") for name in under)]

    def contracts(self, rattle, crates, crate):
        folder = rattle / "library" / crate
        words, key = self.library_words(crates, crate, "contracts")
        specs = spec_files(folder)
        words += [*named_words("--antt", specs), "--untracked", folder / "src" / "lib.rt"]
        self.step(f"{crate}.contracts", words, key + source_key(folder, specs))

    def theorem(self, rattle, crates, crate, wanted):
        folder = rattle / "library" / crate
        words, key = self.library_words(crates, crate, "theorem")
        proofs = proof_files(folder)
        words += self.contracts_words([crate])
        for module in crates[crate]["unproved"]:
            words += ["--unproved-module", module]
        words += [*named_words("--antt", proofs), "--sliced", "--untracked", folder / "src" / "lib.rt"]
        self.step(f"{crate}.theorem", words, key + [self.key(f"{crate}.contracts")] + source_key(folder, proofs), wanted)


def source_key(folder, antt):
    sources = sorted(path for path in (folder / "src").rglob("*") if path.is_file())
    return [f"{path.relative_to(folder / 'src')} {digest(path)}" for path in sources] + [f"{name} {digest(path)}" for name, path in antt]


def remove(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def write_if_changed(path, text):
    if not path.is_file() or path.read_text() != text:
        path.write_text(text)


def memory_available():
    """In MB, or None."""
    try:
        return int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text()).group(1)) // 1024
    except (OSError, AttributeError):
        return None


def library_crates(rattle):
    """What the BUILD file of each library crate says that its proof depends on."""
    crates = {}
    for crate in LIBS:
        path = rattle / "library" / crate / "BUILD.bazel"
        found = [attributes for rule, attributes in bazel_calls(path) if rule == "rattle_library" and attributes.get("name") == crate]
        if len(found) != 1:
            raise ProofError(f"{path} does not declare the crate `{crate}` as expected")
        spec = found[0]
        if spec.get("axioms") or spec.get("logic") or not spec.get("sliced"):
            raise ProofError(f"{path}: this tool knows no library crate with such attributes; it was made for revision 3237c14 of Rattle")
        deps = [label.rsplit("/", 1)[1] for label in spec.get("deps", [])]
        if spec.get("uses_core", True) and "core" not in deps:
            deps.insert(0, "core")
        crates[crate] = {"deps": deps, "depth": spec.get("needs_type_depth"), "unproved": spec.get("unproved", [])}
    return crates


def logic_libraries(rattle, name):
    """(library, label) in order, of one logic of rattle/bazel/BUILD.bazel."""
    path = rattle / "bazel" / "BUILD.bazel"
    for rule, attributes in bazel_calls(path):
        if rule == "logic" and attributes.get("name") == name:
            return [(library, label) for label, library in attributes["libraries"].items()]
    raise ProofError(f"{path} has no logic named {name}")


def label_folder(rattle, label):
    """The folder of an antt library, which has a src/."""
    if label.startswith("//antt:"):
        for rule, attributes in bazel_calls(rattle / "antt" / "BUILD.bazel"):
            if rule == "antt_own_library" and attributes.get("name") == label.removeprefix("//antt:"):
                folder = rattle / "antt" / attributes["folder"]
                # rattle/antt/lib is a link into antt/, which a copy or an archive may lack
                return folder if folder.is_dir() else rattle.parent / "antt" / attributes["folder"]
        raise ProofError(f"{rattle}/antt/BUILD.bazel has no library {label}")
    return rattle / label.removeprefix("//")


def hash_line(library, source):
    """The line for --logic-hashes, as rattle/bazel/hash_library.sh writes it."""
    files = sorted(str(path.relative_to(source)) for path in source.rglob("*.antt"))
    data = b"".join((source / name).read_bytes() + b"\0" for name in files)
    return " ".join([library, hashlib.sha256(struct.pack("<Q", len(data)) + data).hexdigest(), *files])


def call_table(rattle, target):
    """Writes the library RattleCallTable, which is a part of the checkout's model of x86 under other names, as
    rattle/bootstrap/steps.sh does. rattle/logic/linux/table/model.lock lists the files, with their hashes."""
    children = {}
    for line in (rattle / "logic/linux/table/model.lock").read_text().splitlines():
        expected, name = line.split()
        lines = (rattle.parent / "x86-model" / name).read_text().splitlines(keepends=True)
        end = 0  # where the license header ends, which the hash leaves out
        for index, text in enumerate(lines):
            if (index == 0 and not text.startswith("-- Copyright ")) or not re.fullmatch(r"--( [^\r]*)?\n", text):
                break
            if text.startswith(("-- SPDX-License-Identifier: ", "-- Modified by ")):
                end = index + 1
        body = "".join(lines[end:])
        if hashlib.sha256(body.encode()).hexdigest() != expected:
            raise ProofError(f"{name} in the checkout's model of x86 differs from rattle/logic/linux/table/model.lock")
        module = name.split("/", 3)[3]
        (target / module).parent.mkdir(parents=True, exist_ok=True)
        (target / module).write_text(re.sub(r"\bX86(User)?\.([A-Z])", r"RattleCallTable.\2", body))
        parent = target
        for part in module.removesuffix(".antt").split("/"):
            children.setdefault(parent, {})[f"pub mod {part}\n"] = None
            parent = parent / part
    for parent, modules in children.items():
        if not parent.with_name(parent.name + ".antt").exists():
            (parent / "Lib.antt").write_text("".join(modules))
