# Packaging

From an empty folder to a wheel that someone else can install without a compiler. The tool for this is the command
`pyttle`. It is to pyttle what maturin is to PyO3, only much smaller: it starts projects, builds them into your virtual
environment, and makes wheels. It is also the build backend that `pip install .` uses.

- [1. Install the tool](#1-install-the-tool)
- [2. Start a project](#2-start-a-project)
- [3. Build it into your environment](#3-build-it-into-your-environment)
- [4. Make a wheel](#4-make-a-wheel)
- [5. Add Python files and types](#5-add-python-files-and-types)
- [pyproject.toml](#pyprojecttoml)
- [Installing from source](#installing-from-source)
- [Free-threaded Python](#free-threaded-python)
- [The Rattle compiler](#the-rattle-compiler)
- [Tags: where a wheel runs](#tags-where-a-wheel-runs)
- [Licenses](#licenses)
- [Reproducible builds](#reproducible-builds)
- [Limits](#limits)
- [When something goes wrong](#when-something-goes-wrong)

## 1. Install the tool

To build, you need what the [tutorial](getting-started.md) needs: Linux on x86-64, Python 3.11 or later with its headers,
a Rust toolchain, and a C compiler with binutils. Then, in a virtual environment:

```sh
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install pytest "pyttle @ git+https://github.com/thevilledev/pyttle"
```

pyttle is not on PyPI. If someone puts a package of that name there, it is another one, so always give the URL. A path to
a clone works as well: `python3 -m pip install /path/to/pyttle`. The package has pyttle's crates and tools in it, and
needs no other package.

## 2. Start a project

<!-- run -->
```sh
pyttle new fastmath
cd fastmath
```

The new folder holds

| File | What it is |
|---|---|
| `src/lib.rt` | the crate, with a function `greet` and a class `Circle` |
| `rattle.toml` | the [manifest](building.md#the-manifest): one crate, which needs pyttle |
| `pyproject.toml` | the name and version, and that pyttle builds it |
| `tests` | a test |
| `.gitignore` | leaves out what builds make |

A project's `rattle.toml` says `deps = ["pyttle"]` and needs no `include`: the pyttle that runs the build brings the crate.

You have a module already, such as the tutorial's? Put a `pyproject.toml` like that of a new project beside its `rattle.toml`,
with the name of its crate, and take the line `include` out.

## 3. Build it into your environment

<!-- run -->
```sh
pyttle develop
python3 -m pytest
```

`pyttle develop` builds the extension and installs the project into the active virtual environment, so that every Python
of that environment finds it. The installed copy leads back to this folder: run `pyttle develop` again after a change to
Rattle code, and start a new Python.

<!-- session: fastmath -->
```pycon
>>> import fastmath
>>> fastmath.greet("Rattle")
'Hello, Rattle!'
>>> fastmath.Circle(1.5).scaled(2.0)
Circle(3.0)
```

This is a development build, which compiles quickly. `--release` makes a fast one.

## 4. Make a wheel

<!-- run -->
```sh
pyttle build
```

This leaves two files in `dist/`:

- `fastmath-0.1.0-cp311-abi3-manylinux_2_34_x86_64.whl`, the wheel: a release build that runs on Python 3.11 to 3.15. The
  last part depends on your system ([Tags](#tags-where-a-wheel-runs)).
- `fastmath-0.1.0.tar.gz`, the *sdist*: the sources, for those who want to build it themselves.

Give the wheel to someone, and this is all they need, on a machine without any compiler:

```sh
python3 -m pip install fastmath-0.1.0-cp311-abi3-manylinux_2_34_x86_64.whl
```

`pyttle build --wheel` and `--sdist` make one of the two, `--out DIR` puts them elsewhere.

## 5. Add Python files and types

An extension often comes with Python code around it. Put that into a folder with the package's name, and name the folder
in `pyproject.toml`:

<!-- file: pyproject.toml -->
```toml
[build-system]
requires = ["pyttle @ git+https://github.com/thevilledev/pyttle"]
build-backend = "pyttle"

[project]
name = "fastmath"
version = "0.2.0"
description = "Circles, fast"
requires-python = ">=3.11"

[tool.pyttle]
crate = "fastmath"
package = "python/fastmath"
```

The package `fastmath` now consists of that folder, and the extension goes into it as `fastmath.fastmath`:

<!-- file: python/fastmath/__init__.py -->
```python
"""Circles, fast."""

from .fastmath import Circle, greet

__all__ = ["Circle", "greet", "total_area"]


def total_area(radii):
    return sum(Circle(radius).area for radius in radii)
```

Everything in the folder is packaged, so type stubs need nothing special. Type checkers read `__init__.pyi`, if there is
an empty file `py.typed` beside it:

<!-- file: python/fastmath/__init__.pyi -->
```python
from collections.abc import Iterable

class Circle:
    def __init__(self, radius: float) -> None: ...
    @property
    def area(self) -> float: ...
    def scaled(self, factor: float) -> Circle: ...

def greet(name: str, punctuation: str = "!") -> str: ...
def total_area(radii: Iterable[float]) -> float: ...
```

<!-- run -->
```sh
touch python/fastmath/py.typed
pyttle develop
python3 -m pytest
pyttle build
```

<!-- session: fastmath -->
```pycon
>>> import fastmath
>>> round(fastmath.total_area([1, 2]), 3)
15.708
>>> fastmath.fastmath.__name__
'fastmath.fastmath'
```

`pyttle develop` puts the extension into `python/fastmath`, and changes to Python files there count at once. To give the
extension another name, such as `_native`, write `modules = ["_native"]` into `rattle.toml` and use that name in
`pymodule!`.

## pyproject.toml

`[project]` is the [standard table](https://packaging.python.org/en/latest/specifications/pyproject-toml/), and all of it
works: dependencies, scripts, entry points, license files and the rest. pyttle finds out no value by itself, so nothing
but `license-files` can be `dynamic`, and the version has to be in its normal form (`1.0rc1`, not `1.0-RC1`).

`[tool.pyttle]` has three keys, all optional:

| Key | Meaning | Default |
|---|---|---|
| `crate` | the extension crate of `rattle.toml` | the only one there is |
| `backend` | the compiler, `"rustc"` or `"rattle"` | `"rustc"` |
| `package` | a folder with Python files, which becomes the package that the extension is in | none: the extension is a top-level module |

Options of the command, and for `pip`, `build` and `uv` the same as settings, override it for one build:

| Command | Setting | Meaning |
|---|---|---|
| `--backend rattle` | `-C backend=rattle` | the compiler |
| `--abi abi3t` | `-C abi=abi3t` | the [flavor](#free-threaded-python) |
| `--headers PYTHON` | `-C headers=PYTHON` | the Python whose headers the C files get |
| `--no-release`, `--release` | `-C release=false` | a development build; the default for `develop` and `pip install -e` |

An sdist holds every file of the project that git does not ignore, tracked or not, except hidden ones. Without git, it holds
every file but hidden ones, `build/`, `dist/` and virtual environments. All crates of the project have to be inside its
folder. If one is not, `pyttle build` says so.

## Installing from source

`pyproject.toml` makes a project installable by the usual tools. Each of them installs pyttle from the URL under
`[build-system]` into a temporary environment first, and then builds:

```sh
python3 -m pip install .                    # a release build
python3 -m pip install -e .                 # what `pyttle develop` does
python3 -m build                            # sdist and wheel, with the package `build`
python3 -m pip install "fastmath @ git+https://github.com/you/fastmath"
```

Whoever installs from source needs the compilers and headers, and access to pyttle's repository. **As long as that
repository is private, only people with access to it can build your project**, from an sdist too. They need git to be
signed in. A wheel needs neither.

`pyttle new` writes down where your own copy of pyttle came from: the URL with its exact commit, or a folder. Change a
folder to a URL before you share the project, and move the commit when you want a newer pyttle.

Nothing else is downloaded. The Rust part of the build has no crates from crates.io, and cargo runs offline.

## Free-threaded Python

Free-threaded Python (`python3.15t`) needs a wheel of its own, of the [flavor](building.md#the-two-flavors) `abi3t`.
Run by such a Python, `pyttle` and `pip` make that one. To make both from any Python, with `python3.15t` on `PATH` or
named with `--headers`:

```sh
pyttle build --abi abi3 --abi abi3t
```

| Wheel | CPython 3.11 to 3.14 | 3.15 and later | 3.15t and later |
|---|---|---|---|
| `cp311-abi3` | yes | yes | no |
| `cp315-abi3.abi3t` | no | yes | yes |

Offer both, and `pip` and `uv` choose. A regular 3.15 can use either, and they prefer the second one, as the newer of the two.
It is a little slower there; `pip install` of the first file by name avoids that. Free-threaded 3.13 and 3.14 have no stable
ABI, so they get neither. Versions after 3.15 are what the tags promise by the rules of the stable ABI, and untested.

## The Rattle compiler

With `backend = "rattle"`, or `--backend rattle` for one build, the project is built by the Rattle compiler. `RATTLE` and
`RATTLE_STD` name it, as [everywhere](building.md#the-rattle-backend).

```sh
pyttle build --backend rattle
```

Such wheels differ in three ways:

- **They need a processor with AVX2**, of the level x86-64-v3 (Intel since 2013, AMD since 2015, some low-cost ones not at
  all). Rattle makes code for no other. On an older processor, Python dies with an illegal instruction. No wheel tag can say
  this, so they are tagged `linux_x86_64` instead of `manylinux`.
- They refuse to load on Python 3.14.0, which has a bug that they run into, and on 3.16 and later, which nobody has tried
  yet ([Architecture](architecture.md#where-they-differ) says why). The tag allows both, so tell pip in
  `[project]`: `requires-python = ">=3.11, !=3.14.0, <3.16"`.
- Whoever installs the project from source needs the Rattle compiler, which hardly anyone has. For a project that others
  build, leave the default at `rustc`.

## Tags: where a wheel runs

The end of a wheel's name says where it runs, and `pip` refuses it elsewhere. pyttle derives the three parts as follows.

**Python and ABI** follow from the flavor. `cp311-abi3` stands for regular builds of CPython 3.11 and later.
`cp315-abi3.abi3t` stands for CPython 3.15 and later, regular or free-threaded. It is the tag that
[PEP 803](https://peps.python.org/pep-0803/) gives to files that are compiled for both. Before it makes a wheel, pyttle
checks that the file uses nothing outside that ABI.

**The platform** is read off the file that was built: which versions of glibc's symbols it needs, and which libraries.
`manylinux_2_34_x86_64` is a promise that the wheel runs on every x86-64 Linux with glibc 2.34 or later. The number is the
newest symbol version in the file. It is never below 2.17, the oldest glibc that Rust supports.

The number depends on the system you build on, so for older systems build on an older one. The images of the
[manylinux project](https://github.com/pypa/manylinux) are made for that, though pyttle was not tested in them. For comparison, `ldd --version` shows a system's
glibc; Ubuntu 22.04 has 2.35, Debian 12 has 2.36, and RHEL 9 has 2.34.

A file that needs any other library, or a newer processor, is tagged `linux_x86_64`, and the build says why. This tag
promises nothing. `pip` installs it on any x86-64 Linux, whether it runs there or not, and PyPI does not take it.

pyttle can see a processor requirement only where a compiler has noted it. So do not set `-C target-cpu` in `RUSTFLAGS` or
in a cargo configuration for wheels that you give to others.

## Licenses

A module contains other people's code: pyttle, and the standard library of its compiler ([NOTICE](../NOTICE)). Their
licenses ask for their texts to come along, so each wheel has them in its folder `*.dist-info/licenses/third-party`:

| Folder | What is in it | Where it comes from |
|---|---|---|
| `pyttle` | the license and notice of pyttle | the package |
| `rust` | `COPYRIGHT-library.html`, the notices of Rust's library and of the crates in it, and the licenses that it names | `share/doc/rust` of the toolchain that built the module |
| `rattle` | the notices of Rattle, and the licenses in its `library` folder | `$RATTLE_STD/licenses`, or the checkout that the compiler lies in |

`tools/rattle-std.sh` makes `$RATTLE_STD/licenses`. If your folder is from before it did, this adds the texts:

```sh
sh tools/rattle-std.sh --licenses /path/to/rattle "$RATTLE_STD"
```

If the texts are not there, the build says `WARNING: the wheel lacks ..`, and goes on. The toolchain that rustup
installs has them (tested with 1.97). The Rust packages of Linux distributions may put them elsewhere or leave them out, and
pyttle does not look for them there.

Your own license is up to you. Files named `LICENSE*`, `COPYING*`, `NOTICE*` or `AUTHORS*` are included, or those that
`license-files` names. Set `license` to an [SPDX expression](https://spdx.org/licenses/), such as `"MIT"`. With an explicit
`license-files`, the texts of the others are still in the wheel, but its metadata does not list them unless
`dynamic = ["license-files"]` is there too. That is a rule of the standard.

## Reproducible builds

The same sources give the same wheel, byte for byte, in whatever folder they are and whether pip or `pyttle build` makes
it. This holds for release builds with the same pyttle, compilers and Python: the version of Python matters because its headers and its
compression go into the wheel. Files in the archives have the time in `SOURCE_DATE_EPOCH`, or else 1 January 1980. No path of
your machine gets into a wheel, unless a crate of yours lies outside the project's folder.

## Limits

- Linux on x86-64 only, with glibc. No macOS, Windows, musl or Arm, and no cross-compiling.
- The oldest glibc is that of the system you build on, and never older than 2.17. A Rattle build also needs AVX2.
- One extension crate per project, though it can use any number of other crates.
- Building from source needs a C compiler and Rust, or Rattle. Only a wheel does without.
- pyttle is not on PyPI, and has no command for uploading anything there.
- The table `[tool.pyttle]` and the command know nothing of proofs. [`tools/prove.py`](verified.md) runs in the clone.
- It is an [experiment](../README.md#limits-you-should-know), in a wheel as much as elsewhere.

## When something goes wrong

| Message | What to do |
|---|---|
| `there is no cc on PATH`, `there is no cargo on PATH` | install a C compiler, or [Rust](https://rustup.rs). Someone who only wants to use the module should get a wheel. |
| `no Python.h in ..` | install the Python headers: `python3-dev` on Debian and Ubuntu |
| `there is no Rattle compiler` | set `RATTLE` and `RATTLE_STD`, or build with rustc |
| `no virtual environment is active` | `pyttle develop` installs only into one: activate it |
| `no crate named ..` | `crate` in `pyproject.toml`, or `deps` in `rattle.toml`, names a crate that is not in `rattle.toml` |
| `.. would not be in the sdist` | the file is outside the project, or git ignores it |
| `the module is not abi3, so no wheel can say so` | a C file uses functions outside the stable ABI: see [the tools](building.md#the-tools) |
| `is not a supported wheel on this platform` (pip) | the wheel is for another Python, or for a newer glibc than this system has: see [Tags](#tags-where-a-wheel-runs) |
| `Repository not found`, or git asks for a password | no access to pyttle's repository: see [Installing from source](#installing-from-source) |
| `ModuleNotFoundError` after `pyttle develop` | `build/` was deleted: run it again |

Other errors come from the compiler; [Building](building.md#when-something-goes-wrong) explains the common ones.
