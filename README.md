# pyttle

pyttle lets you write Python extension modules in [Rattle](https://github.com/anthropics/rattle), the way
[PyO3](https://pyo3.rs) does it for Rust.

Rattle is a young language that looks much like Rust. It has a compiler of its own, for x86-64 Linux, and is built
for proving programs correct. pyttle is a small framework that turns Rattle functions and types into Python functions
and classes. Its crates are written in the part of Rattle that rustc also accepts, so you can try everything with an
ordinary Rust toolchain first.

> **An experiment.** Use it to learn from, not in production. It is not affiliated with PyO3 or with Anthropic, and
> it is not published on PyPI or crates.io.

## What it looks like

This is a whole module, `sketch`:

<!-- module: sketch -->
```rust
#![dialect(Rust)]
#![recursion_limit = "512"]

use std::alloc::Heap; // @rattle
#[global_allocator] // @rattle
static HEAP: Heap = Heap; // @rattle

use pyttle::{Exc, PyErr, PyModule, PyResult, Python, pyclass, pyfunctions, pymodule};

pyfunctions! {
    mod sketch_fns;

    /// Greets someone.
    fn greet(name: &str, punctuation: &str = "!") -> String {
        format!("Hello, {}{}", name, punctuation)
    }
}

pub struct Circle { radius: f64 }

pyclass! {
    mod circle_glue;
    /// A circle around the origin.
    class Circle("sketch.Circle") {
        #[new]
        fn new(radius: f64) -> PyResult<Circle> {
            if radius < 0.0 {
                return Err(PyErr::new(Exc::ValueError, "the radius must not be negative"));
            }
            Ok(Circle { radius })
        }

        #[getter]
        fn area(&self) -> f64 { std::f64::consts::PI * self.radius * self.radius }

        fn __contains__(&self, point: (f64, f64)) -> bool {
            point.0 * point.0 + point.1 * point.1 <= self.radius * self.radius
        }
    }
}

fn sketch_init(_py: Python, module: &PyModule) -> PyResult<()> {
    sketch_fns::register(module)?;
    module.add_class::<Circle>()
}

pymodule!(PyInit_sketch, "sketch", "A circle and a greeting.", sketch_init);
```

And this is Python using it:

<!-- session: sketch -->
```pycon
>>> import sketch
>>> sketch.greet("Rattle")
'Hello, Rattle!'
>>> circle = sketch.Circle(2)
>>> circle.area, (1, 1) in circle
(12.566370614359172, True)
>>> sketch.Circle(-1)
Traceback (most recent call last):
  ...
ValueError: the radius must not be negative
```

The test suite builds and runs this page's code, like all code in the documentation.

## Quick start

You need Linux on x86-64, Python 3.11 to 3.15 with its headers (`python3-dev`), a C compiler as `cc`, and a Rust
toolchain (tested with 1.97). Free-threaded Python works from 3.15 on: see
[The two flavors](docs/building.md#the-two-flavors).

```sh
git clone https://github.com/thevilledev/pyttle && cd pyttle
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install pytest numpy

python3 tools/pyext.py build hello                          # rustc is the default backend
PYTHONPATH=build/py/shadow python3 examples/hello/demo.py

python3 tools/pyext.py test examples                        # build and test all six examples
```

### A module of your own

The command `pyttle` starts a project, builds it into your virtual environment, and makes wheels. Install it from this
repository; it is not on PyPI.

```sh
python3 -m pip install "pyttle @ git+https://github.com/thevilledev/pyttle"     # or the path of a clone
pyttle new fastmath && cd fastmath
pyttle develop                                              # build, and install into the virtual environment
python3 -m pytest
pyttle build                                                # dist/fastmath-0.1.0-cp311-abi3-manylinux_2_34_x86_64.whl
```

[Packaging](docs/packaging.md) goes through these steps. The [tutorial](docs/getting-started.md) writes a module by hand, in
an empty folder, and explains its code.

### With the Rattle compiler

The Rattle compiler is the real target. It has to be bootstrapped from source, which takes
hours and 32 GiB of memory ([steps](docs/building.md#the-rattle-backend)). With a compiler at hand:

```sh
sh tools/rattle-std.sh /path/to/rattle ../rattle-std        # collects its standard library, prints the next line
export RATTLE=/path/to/rattle/rattle/build/rattle RATTLE_STD=/path/to/rattle-std
python3 tools/pyext.py test examples --backend rattle
```

Both backends compile the same sources and must pass the same tests.

## Features

- Functions with defaults, keyword arguments, `*args`, `**kwargs`, docstrings and `inspect` signatures.
- Classes with constructors, properties, static and class methods, special methods, Python subclassing, weak
  references, and mutable classes guarded at run time.
- Conversions for numbers, text, bytes, options, tuples, lists, dicts and sets, and for your own types.
- Exceptions: every builtin you are likely to need, classes of your own, `?` on standard errors.
- NumPy arrays in and out without copies, through the buffer protocol.
- Releasing the GIL, Ctrl-C handling, and a guard against runaway recursion between Python and native code.
- One binary for Python 3.11 to 3.15 (limited API, `abi3`).
- Free-threaded Python 3.15 (`python3.15t`), as a second binary from the same sources (`abi3t`). The compiler refuses classes
  that are not made for threads.
- [Packaging](docs/packaging.md): `pip install .`, `pip install -e .`, and wheels that need no compiler to install.
- Build and test tools that need only Python's standard library, and pytest for the tests.

## Compared with PyO3

| PyO3 | pyttle |
|---|---|
| `#[pyfunction]`, `#[pyclass]`, `#[pymethods]`, `#[pymodule]` | `pyfunctions!`, `pyclass!`, `pymethods!`, `pymodule!` (Rattle has no procedural macros) |
| `#[pyo3(signature = ..)]` | defaults in the parameter list, `VarArgs`, `VarKwargs` |
| `Bound<'py, T>`, `Py<T>`, `Python<'py>` | `&PyObject`, `PyObject`, `Python` without a lifetime |
| `#[pyclass(frozen)]` or not | frozen by default, flag `mutable` |
| `rust-numpy` | the buffer protocol: `PyBuffer`, `NativeArray` |
| maturin | the command and build backend `pyttle` ([Packaging](docs/packaging.md)); no uploads, no other platforms |

Missing: panics as exceptions, `__traverse__`, inheritance between native classes, attaching native threads to
Python, async, free-threaded builds before 3.15, PyPy, and any platform but x86-64 Linux. The [full comparison](docs/pyo3.md)
has the details.

## Limits you should know

- **Rattle's verification guarantees do not apply to a module.** The framework carries no Rattle contracts, and Rattle
  builds are linked with `--unproved`. What stands behind this code is tests, not proofs. Rattle's own documentation
  says of unproved builds that it makes no guarantees, and that even safe code can corrupt memory. You can have a crate
  below your module proved: see [Verified cores](docs/verified.md) for what that covers.
- **A panic ends the Python process**, and so does running out of memory in an ordinary allocation. There is no
  `PanicException`. Return errors instead; [Errors](docs/guide/errors.md#panics) says how to stay clear.
- **On free-threaded Python, tests stand behind the threads too.** The compiler checks your classes, and pyttle's own code was
  tested with many threads at once, which finds races but proves none absent. Arrays that another thread writes to while you
  read them are [your responsibility](docs/guide/buffers.md#arrays-that-change), and object arrays are refused.
- Rattle is a research preview ("not maintained", its README says), and this repository was tested with one revision
  of it.

## Documentation

- [Getting started](docs/getting-started.md): from an empty folder to an imported module
- [Packaging](docs/packaging.md): from an empty folder to a wheel that someone else can install
- [Guide](docs/guide/README.md): functions, classes, errors, conversions, NumPy, threads, memory
- [Examples](examples/README.md): six small modules
- [Verified cores](docs/verified.md): having the pure part of a module proved correct (optional)
- [Building](docs/building.md): both backends, the manifest, all tools
- [Architecture](docs/architecture.md): how it works, from the macros to the C API
- [PyO3 comparison](docs/pyo3.md)

## Repository layout

| Path | Contents |
|---|---|
| `crates/pyttle` | the framework: objects, conversions, classes, macros, and a small C shim (`csrc/pyshim.c`) |
| `crates/pyttle_ffi` | the raw layer: imported C-API functions, constants, struct layouts |
| `crates/pydemo` | the test extension; every feature has a function or class here |
| `examples` | the example modules |
| `python/pyttle` | the Python package: the command `pyttle` and the build backend |
| `tests` | `py/pydemo` (the suite of the test extension), `tools`, `docs`, `packaging` |
| `tools` | build, test and check tools |
| `docs` | the documentation |
| `rattle.toml` | the manifest: which crates there are |
| `pyproject.toml` | makes this repository installable as the package `pyttle` |

`sh tools/check.sh` runs every check and test of the repository.

## License

[Apache License 2.0](LICENSE). Copyright 2026 thevilledev. [NOTICE](NOTICE) says what a built module contains besides
this code.
