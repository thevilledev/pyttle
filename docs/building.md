# Building and tools

- [The two backends](#the-two-backends)
- [The two flavors](#the-two-flavors)
- [The rustc backend](#the-rustc-backend)
- [The Rattle backend](#the-rattle-backend)
- [The manifest](#the-manifest)
- [The tools](#the-tools)
- [Environment variables](#environment-variables)
- [Tests](#tests)
- [Proofs](#proofs)
- [Shipping a module](#shipping-a-module)
- [When something goes wrong](#when-something-goes-wrong)

## The two backends

Every crate builds two ways, from the same sources:

| | `--backend shadow` (default) | `--backend rattle` |
|---|---|---|
| Compiler | rustc, through cargo | the Rattle compiler |
| Role | the quick one, for writing and checking code | the real target |
| Set-up | a Rust toolchain | a bootstrapped Rattle compiler and its standard library |
| Result | `build/py/shadow/MODULE.abi3.so` | `build/py/rattle/MODULE.abi3.so` |

The rustc build is called *shadow* because it follows the Rattle build like one: the tools mirror the crates into a
Cargo workspace under `build/shadow`. The code is the same. [Architecture](architecture.md#two-builds-of-one-source)
explains how one source serves both, and how the results differ.

Both need Linux on x86-64, a C compiler as `cc`, and Python 3.11 to 3.15 with its headers. The Python that runs
`tools/pyext.py` provides the headers; the module it builds runs on Python 3.11 to 3.15, whichever of them that is.
The tools use only Python's standard library.

## The two flavors

A module is built for one of CPython's two stable ABIs, from the same sources and with either backend:

| | `--abi abi3` | `--abi abi3t` |
|---|---|---|
| Runs on | CPython 3.11 to 3.15, regular builds | CPython 3.15, free-threaded (`python3.15t`) and regular |
| Result | `build/py/shadow/MODULE.abi3.so` | `build/py/shadow-abi3t/MODULE.abi3t.so` |
| Headers | any of those versions | Python 3.15 or later, either build |
| Classes | any type | `Send + Sync` types ([threads](guide/threads.md#what-the-compiler-checks)) |

`abi3` is what you get from a regular Python, as ever, and what you want for it: one file for all versions, and a little
faster. `abi3t` is for free-threaded Python. To support both kinds, build both files and put them side by side: a regular
Python prefers the `.abi3.so`, and `python3.15t` looks only at the `.abi3t.so`.

```sh
python3 tools/pyext.py build hello                                      # abi3: the running Python is a regular one
python3.15t tools/pyext.py build hello                                  # abi3t: the running Python is free-threaded
python3.13 tools/pyext.py build hello --abi abi3t --headers python3.15t # abi3t: said so, with another Python's headers
python3.13 tools/pyext.py test hello --python python3.13 --python python3.15t   # each gets the flavor it needs
```

Without `--headers`, the tools take the headers of the running Python if it has the right ones, else those of the first
`--python`, or `python3.15t` or `python3.15` on `PATH`, that does.

Code that differs between the flavors goes into the file `src/flavor.rs` of a crate, under `#[cfg(feature = "abi3t")]` or
`#[cfg(not(feature = "abi3t"))]`. It is a `.rs` file because Rattle knows such conditions only there. C files can ask for
`#ifdef Py_TARGET_ABI3T`; the first line that they have to start with (see [below](#the-tools)) may then stand between
`#ifndef Py_TARGET_ABI3T` and `#endif`.

## The rustc backend

```sh
python3 tools/pyext.py build hello              # -> build/py/shadow/hello.abi3.so
python3 tools/pyext.py build hello --release    # optimized
PYTHONPATH=build/py/shadow python3 -c 'import hello; print(hello.greet("you"))'
```

The crates use Rust's edition 2024 and are tested with rustc 1.97. No crate from crates.io is involved.

## The Rattle backend

**1. Get the compiler.** Rattle documents no binary download. Its
[README](https://github.com/anthropics/rattle/blob/main/rattle/README.md#building-from-source) describes the bootstrap:
four to six hours on 12 cores with 32 GiB of memory, with rustup and the GNU tools installed.

```sh
git clone https://github.com/anthropics/rattle
cd rattle/antt && rustup target add x86_64-unknown-linux-musl
cd ../rattle && ./bootstrap.sh          # leaves the compiler in build/rattle
```

This repository is tested with revision `3237c14` of Rattle, its initial release.

**2. Collect the standard library.** From the root of this repository:

```sh
sh tools/rattle-std.sh /path/to/rattle ../rattle-std
```

This copies the compiled library that the bootstrap left behind into a new folder, in the form the tools expect, and
prints the `export` line for the next step. (If the bootstrap's files are gone, it builds the library with Bazel.
That way has only been tested with a stand-in for Bazel.) `sh tools/rattle-std.sh --check DIR` checks a folder.

**3. Build.**

```sh
export RATTLE=/path/to/rattle/rattle/build/rattle RATTLE_STD=/path/to/rattle-std
python3 tools/pyext.py build hello --backend rattle              # -> build/py/rattle/hello.abi3.so
python3 tools/pyext.py build hello --backend rattle --release    # one whole-program object at -O3
```

A development build of a small module takes a few seconds, and only what changed is compiled again. Release builds
take longer and make faster code. They print `note: this code is specialized, so no theorem covers it`, which is
only information.

Modules are linked with `--unproved`: the framework carries no contracts, and nothing is proved about a module. See
[Architecture](architecture.md#what-is-not-proved).

## The manifest

`rattle.toml` lists the crates of a workspace. The tools use the nearest one at or above the current folder, or this
repository's if there is none, and write to `build/` beside it.

```toml
include = ["../pyttle/rattle.toml"]    # optional: crates of other manifests, as far as they are needed

[crates.hello]
path = "hello"             # the crate's folder; the root file is src/lib.rt
deps = ["pyttle"]        # direct dependencies
kind = "pyext"             # "pyext" (a Python module), "lib" (default) or "bin"
```

Further keys of a crate:

| Key | Meaning |
|---|---|
| `modules` | Python module names in the file, default the crate's name. The first one names the file; each needs its `PyInit_` function (`pymodule!`). |
| `csrc` | C files to link. An extension links those of every crate below it, so `pyttle`'s shim needs no mention. |
| `stack`, `foreign_stack` | Rattle backend: bytes of the module's own stack (16 MiB; at least 128 KiB) and of the part kept for C code (4 MiB). |
| `max_lines` | a higher limit for the linter's rule on crate size |
| `proved` | `true` for a `lib` that `tools/prove.py` proves ([Proofs](#proofs)); no build looks at it |
| `license` | copied into the generated `Cargo.toml` (or once for all crates, in a table `[package]`) |

The crate `pyttle` needs no `include`: if no manifest has it, the tools take the one of the repository or package that they
lie in themselves.

A crate can also be split: put pure Rattle code in a `lib` crate, name it in `deps`, and test it with `#[test]`
functions, without Python (see `tools/rattle-build --test` below).

## The tools

| Command | What it does |
|---|---|
| `tools/pyext.py build NAME..` | builds extension modules |
| `tools/pyext.py test NAME.. [-- PYTEST ARGS]` | builds them, then runs their tests and the checks below |
| `tools/pyext.py abi NAME..` | checks that a built file imports nothing outside Python's limited API, and that its C files start with `#define Py_LIMITED_API 0x030B0000` |
| `tools/pyext.py check-macros NAME..` | checks the size of each `pyfunctions!` and `pyclass!` invocation (40 items, 32 KiB) |
| `tools/shadow.py check\|test [CRATE]` | runs that cargo command on the mirrored crates |
| `tools/rattle-build CRATE` | the Rattle build, step by step; `--dry-run` prints it as a shell script |
| `tools/rattle-build --test CRATE` | runs the `#[test]` functions of a crate without foreign imports on the Rattle build |
| `tools/rattle-std.sh CHECKOUT DIR` | makes the folder for `RATTLE_STD`, with the license texts for wheels in it; `--licenses CHECKOUT DIR` adds only those |
| `tools/lint_rt.py crates examples` | checks the language subset that both compilers accept, `SAFETY:` comments, and explicit panics; `--rules` lists the rules |
| `tools/pyapi_gen.py check\|rt` | checks the list of imported C functions against Python's headers, or regenerates `crates/pyttle_ffi/src/api.rt` from it (and the same for `abi3t`) |
| `tools/check.sh` | runs all checks and tests |
| `tools/prove.py [CRATE..]` | proves the crates with `proved = true` ([Proofs](#proofs)) |
| `pyttle new\|develop\|build` | starts projects, installs them for development, makes wheels ([Packaging](packaging.md)); a package that is installed with pip |

Run them with `python3` (the two `.sh` files with `sh`). `NAME` is a crate, or a folder with crates:
`tools/pyext.py test examples`. Useful options of `tools/pyext.py`: `--backend`, `--abi`, `--release`, `--checked`
([checked mode](guide/memory.md#checked-mode)), `--python PATH` (the Python that runs the tests; repeat it for several),
`--no-build`, `--dry-run`. The tools run compilers under `nice -n 15`; `--no-nice` turns that off.

## Environment variables

| Variable | Meaning | Default |
|---|---|---|
| `RATTLE` | the Rattle compiler | `build/rattle/compiler/rattle` |
| `RATTLE_STD` | the folder with its compiled standard library | `build/rattle/std` |
| `RATTLE_PROOFS` | the library proofs for `tools/prove.py` | `build/rattle/library-proofs` |
| `PYEXT_BACKEND` | the backend when `--backend` is not given | `shadow` |
| `PYTHON_REF` | the Python that runs the tests when `--python` is not given | the one that runs the tool |
| `PYEXT_OUT` | where built modules go, one folder per backend and flavor | `build/py` |
| `RATTLE_OUT` | where the Rattle build keeps its files (`abi3t`: in a folder of that name below it) | `build/rattle` |
| `SHADOW_TARGET_DIR` | cargo's target folder (`abi3t`: in a folder of that name below it) | `build/shadow/target` |
| `CC` | the C compiler of the Rattle backend | `cc` |

Two more matter when a module is imported: `PYTTLE_CHECKED=1` turns on [checked mode](guide/memory.md#checked-mode), and
`PYTTLE_ALLOW_NEWER=1` lets a Rattle-built module load on Python 3.16 or later, which is untested.

Setting the three output folders to private ones lets several builds run side by side.

## Tests

`tools/pyext.py test NAME` runs, each file in a process of its own:

- `test_*.py` in the crate's folder, in its `tests` folder, and in the folder `tests/py/<NAME>` of the workspace;
- `tests/py/test_abi.py` of this repository: the symbol audit, the import with warnings as errors, that the GIL stays off
  on a free-threaded Python, and the import on each `python3.11` to `python3.15` (`abi3t`: `python3.15` and `python3.15t`)
  that is installed;
- `tests/py/test_demo.py`, if the crate has a `demo.py`: it runs and prints what the README beside it shows.

The Python needs pytest, and numpy for the array tests. To test on other Python versions, use `--python`, once for
each; one that has no pytest borrows that of the running one:

```sh
python3 tools/pyext.py test pydemo                                        # the suite of the framework
python3 tools/pyext.py test pydemo --backend rattle --checked
python3 tools/pyext.py test pydemo --no-build --python python3.11         # the same file on another Python
python3 tools/pyext.py test pydemo examples --python python3.13 --python python3.14 --python python3.15t
python3 -m pytest                                                         # the tests of the tools and of these pages
```

`PYTHONS="python3.11 python3.14 python3.15t" sh tools/check.sh` adds these versions to the tests of the extensions. Each
gets the flavor it needs. `--abi abi3t` tests that flavor on a regular Python 3.15 as well.

`tests/py/pydemo/test_free_threading.py` lets many threads loose on the same objects, for a second per test where there is no
GIL. `PYTTLE_RACE_SECONDS=30` makes it more thorough. The tests of these pages use `python3.15t`, if it is on `PATH`, to show
that the code works there too; `PYTHON_ABI3T` names another one, such as one that has NumPy.

`tests/packaging` builds wheels of a new project and two examples, installs them into clean environments on every Python there
is, and checks where pip refuses them. It takes a few minutes, so it runs in `tools/check.sh` and not with plain `pytest`:

```sh
PACKAGING_BACKENDS="shadow rattle" python3 -m pytest tests/packaging
```

`test_binding.py` also compares the argument binder with Python's own on random calls, if `hypothesis` is installed.

## Proofs

You can have Rattle prove a crate: that its code is memory safe, and that it keeps the contracts you write. This is
optional. Nothing else on this page needs it, no build runs it, and a crate opts in with one line of the manifest:

```toml
[crates.parser_core]
path = "parser/core"
proved = true

[crates.parser]
path = "parser"
deps = ["pyttle", "parser_core"]
kind = "pyext"
```

Only a `lib` crate can be proved, and it may depend on proved crates only. That rules out `pyttle` and every extension,
because Rattle proves nothing about code that foreign code calls. So put the code worth proving in a crate of its own,
which knows nothing of Python, and call it from a thin extension.

### Set-up

Proofs need the Rattle compiler and its standard library, set up [as above](#the-rattle-backend), and the proofs of that
library, which are made once per compiler:

```sh
python3 tools/prove.py --prepare /path/to/rattle      # -> build/rattle/library-proofs, or $RATTLE_PROOFS
```

This runs the steps of Rattle's own Bazel rules without Bazel, and only reads the checkout. On a machine
with 4 cores it took 11 minutes, up to 8.2 GB of memory, and 3 GB of disk for the result. Steps whose sources have not
changed are skipped the next time. With `--contracts-only` it takes about 3 minutes and 3.1 GB of memory; that is
enough for `--trial`.

### Proving a crate

```sh
python3 tools/prove.py --trial parser_core            # while you write: the open goals, and what may be used for each
python3 tools/prove.py parser_core                    # the proof, from scratch; without a name, of every proved crate
```

A small crate takes about ten seconds. The command ends with status 0 only if every step passed, and then prints what
was established. `python3 tools/prove.py --check` checks just the manifest and the folders, and needs no compiler.

How much a proof says is up to the crate:

- **With no contract**, the crate is proved memory safe: no function of it has undefined behavior. Code in the Rust
  dialect without `unsafe` mostly needs no proof by hand for this. It can still panic, or give a wrong answer.
- **With contracts**, it also keeps those. `#[total]` says that a function does not panic and that it ends, and
  `ensures` what it returns. Their definitions go into `specs/`, and proofs into `proofs/`, both written in AnTT; Rattle's
  [guide](https://github.com/anthropics/rattle/blob/main/rattle/docs/GUIDE.md) explains them.

rustc knows no contracts, so end each of their lines with `// @rattle`, which leaves it out of the rustc build:

```rust
#[total] // @rattle
pub fn larger(x: u64, y: u64) -> u64
    ensures { result ≡ specs.larger x y } // @rattle
{
    if x < y { y } else { x }
}
```

### What a proof is worth

`tools/prove.py` gets a *verdict* from the compiler for a program that contains the crate, which checks the crate's
theorem together with those of the standard library that it rests on. It refuses holes and axioms. This establishes that
the compiler's intermediate code of the crate, its MIR, keeps the contracts. It does not cover

- **the extension module.** It is linked with `--unproved`, as before. Your Python-facing code, `pyttle`, its C shim and
  Python itself are not proved, and a mistake in their `unsafe` code can break a proved crate too;
- **the build of the proved crate itself.** The compiler makes the module's machine code from the same sources by a path
  that no theorem covers, and the rustc build uses another compiler altogether;
- **a caller's side of the contract.** Nothing checks a `requires` when unproved code calls the function. Prefer
  functions without one, which accept every argument;
- **running out of stack or memory**, and how long anything takes.

And it trusts Rattle's front end, which reads the source and the contracts, its executable, which is not itself
verified, and the proof checker. Rattle's
[threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL.md) lists what is known to be
wrong with them. A contract can also say less than it seems to, so read `specs/`, and see that the proof fails when you
break the code.

[Verified cores](verified.md) goes through an example, from the contract to the module.

## Shipping a module

Make a wheel: [Packaging](packaging.md) says how, with the command `pyttle`. It uses the tools of this page.

The `.abi3.so` is also self-contained: copy it to where Python finds it (a folder on `sys.path`, a package), and the `.abi3t.so`
beside it if you build one. The file contains the standard library of its compiler; [NOTICE](../NOTICE) lists whose
notices apply when you distribute it. A wheel has them in it.

## When something goes wrong

| Symptom | Cause |
|---|---|
| `no Python.h in ..` | the Python headers are missing: install `python3-dev` |
| `no compiler at ..`, `no standard library at ..` | `RATTLE` or `RATTLE_STD` is not set, or names the wrong place |
| `ModuleNotFoundError` | the folder of the backend you built is not on `PYTHONPATH` |
| `dynamic module does not define module export function` | `pymodule!` spells another name than the manifest's `modules` |
| `ModuleNotFoundError` .. `was found for a different Python version` | an `.abi3.so` on a free-threaded Python, which looks for `.abi3t.so`: see [the two flavors](#the-two-flavors) |
| `this file is built for abi3, which free-threaded builds do not have` | the same |
| `Cell<..> cannot be shared between threads safely`, `needs an impl of ThreadSafe` | a class that is not made for threads, built for `abi3t`: see [threads](guide/threads.md#what-the-compiler-checks) |
| `the compiler cannot check for threads. Say in pymodule!` | a crate with `unsafe` code or C files, built for `abi3t`: see [threads](guide/threads.md#what-is-up-to-you) |
| `The global interpreter lock (GIL) has been enabled to load module` | the module says `gil_used = true` |
| the old code still runs | a Python process keeps the module it has imported: start a new one |
| `recursion limit reached while expanding` | the crate root lacks `#![recursion_limit = "512"]` |
| `no library proofs at ..` | `tools/prove.py --prepare` was not run for this compiler, or `RATTLE_PROOFS` names the wrong place |
| `no object defines global::extern-allocate`, Rattle backend | the crate root lacks the three `// @rattle` lines |
| Python dies with status 132 (SIGILL) or 134 (SIGABRT) | a panic in native code: see [Errors](guide/errors.md#panics) |
| Python dies with status 133 (SIGTRAP), Rattle backend | the module's stack overflowed: see [threads](guide/threads.md#nested-calls-and-the-stack) |
