# Getting started

This tutorial goes from an empty folder to a Python module written in Rattle, with a function, an error and a
class. It uses the rustc backend, which takes a few seconds; the [last step](#7-the-rattle-backend) builds the same
files with the Rattle compiler.

You need Linux on x86-64 and:

- Python 3.11 to 3.15 with its headers (`python3-dev` on Debian and Ubuntu),
- a Rust toolchain ([rustup](https://rustup.rs)), 1.97 or later,
- a C compiler named `cc`.

You do not need to know Rattle. The code below is in its Rust dialect, and reads like Rust.

## 1. An empty folder

Clone this repository into a folder named `pyttle`, and make a project folder next to it:

```sh
git clone https://github.com/thevilledev/pyttle
python3 -m venv venv && . venv/bin/activate
python3 -m pip install pytest
mkdir my-project && cd my-project
```

The project needs two files. The first is the manifest, `rattle.toml`:

<!-- file: rattle.toml -->
```toml
include = ["../pyttle/rattle.toml"]    # where pyttle comes from

[crates.greeter]
path = "greeter"                       # the crate's folder
deps = ["pyttle"]
kind = "pyext"                         # a Python extension module
```

## 2. The first function

The second file is the crate root, `greeter/src/lib.rt`:

<!-- file: greeter/src/lib.rt -->
```rust
#![dialect(Rust)]
#![recursion_limit = "512"]
//! greeter: my first pyttle module.

use std::alloc::Heap; // @rattle
#[global_allocator] // @rattle
static HEAP: Heap = Heap; // @rattle

use pyttle::{PyModule, PyResult, Python, pyfunctions, pymodule};

pyfunctions! {
    mod greeter_fns;

    /// Greets someone.
    fn greet(name: &str, punctuation: &str = "!") -> String {
        format!("Hello, {}{}", name, punctuation)
    }
}

fn greeter_init(_py: Python, module: &PyModule) -> PyResult<()> {
    greeter_fns::register(module)
}

pymodule!(PyInit_greeter, "greeter", "A small pyttle module.", greeter_init);
```

From top to bottom:

- `#![dialect(Rust)]` tells the Rattle compiler to read Rust syntax. `#![recursion_limit = "512"]` is for rustc,
  because the macros recurse; Rattle ignores it.
- The three lines that end in `// @rattle` choose Rattle's allocator. The rustc build leaves such lines out. Every
  extension has these three in its root, and only there.
- `pyfunctions!` exports the functions inside it. The doc comment becomes the docstring, and `= "!"` is a default
  value. The macro also writes the module `greeter_fns`, named in its first line.
- `greeter_init` fills the module when Python imports it, and `pymodule!` makes that the module's init function.

## 3. Build and import

<!-- run -->
```sh
python3 ../pyttle/tools/pyext.py build greeter
PYTHONPATH=build/py/shadow python3 -c 'import greeter; print(greeter.greet("Rattle"))'
```

The first command leaves `build/py/shadow/greeter.abi3.so`. ("Shadow" is the name of the rustc build; the
[build page](building.md) says why.) The second prints `Hello, Rattle!`. In a Python session:

<!-- session: greeter -->
```pycon
>>> import greeter
>>> greeter.greet(name="you", punctuation="?")
'Hello, you?'
>>> greeter.greet.__doc__, greeter.greet.__text_signature__
('Greets someone.', '(name, punctuation="!")')
>>> greeter.greet(3)
Traceback (most recent call last):
  ...
TypeError: argument 'name': expected str, got int
```

An extension that is already imported does not change when you rebuild it: start a new Python.

## 4. More types, and errors

Conversions follow from the types in the signature. A `BTreeMap` becomes a `dict`, `VarArgs` is Python's `*args`,
and a function that can fail returns `PyResult<T>`. The new version adds two functions and a constant:

<!-- file: greeter/src/lib.rt -->
```rust
#![dialect(Rust)]
#![recursion_limit = "512"]
//! greeter: my first pyttle module.

use std::alloc::Heap; // @rattle
#[global_allocator] // @rattle
static HEAP: Heap = Heap; // @rattle

mod vector;

use pyttle::{Exc, PyErr, PyModule, PyResult, Python, VarArgs, pyfunctions, pymodule};
use std::collections::BTreeMap;

pyfunctions! {
    mod greeter_fns;

    /// Greets someone.
    fn greet(name: &str, punctuation: &str = "!") -> String {
        format!("Hello, {}{}", name, punctuation)
    }

    /// How often each word occurs.
    fn word_counts(text: &str) -> BTreeMap<String, i64> {
        let mut counts = BTreeMap::new();
        for word in text.split_whitespace() {
            let count = counts.entry(String::from(word)).or_insert(0i64);
            *count = count.wrapping_add(1);
        }
        counts
    }

    /// The largest of any number of floats.
    fn largest(values: VarArgs) -> PyResult<f64> {
        let mut found = None;
        for item in values.0.as_object().iter()? {
            let value = item?.extract::<f64>()?;
            found = Some(found.map_or(value, |most: f64| most.max(value)));
        }
        found.ok_or_else(|| PyErr::new(Exc::ValueError, "largest() needs at least one value"))
    }
}

fn greeter_init(_py: Python, module: &PyModule) -> PyResult<()> {
    greeter_fns::register(module)?;
    module.add_class::<vector::Vector>()?;
    module.add(c"VERSION", "1.0")
}

pymodule!(PyInit_greeter, "greeter", "A small pyttle module.", greeter_init);
```

`Err(..)` is raised as a Python exception, and `?` passes one on. Never let the code panic: a panic ends the Python
process. See [Errors](guide/errors.md).

## 5. A class

The new root also names a module `vector`, so this goes into `greeter/src/vector.rt`:

<!-- file: greeter/src/vector.rt -->
```rust
//! A vector in the plane.

use pyttle::{CompareOp, Exc, PyErr, PyResult, pyclass};

pub struct Vector {
    x: f64,
    y: f64,
}

pyclass! {
    mod vector_glue;
    /// A vector in the plane.
    class Vector("greeter.Vector", subclass) {
        #[new]
        fn new(x: f64, y: f64 = 0.0) -> PyResult<Vector> {
            if x.is_nan() || y.is_nan() {
                return Err(PyErr::new(Exc::ValueError, "coordinates must not be NaN"));
            }
            Ok(Vector { x, y })
        }

        /// The length of the vector.
        #[getter]
        fn length(&self) -> f64 {
            (self.x * self.x + self.y * self.y).sqrt()
        }

        /// The vector times `factor`.
        fn scaled(&self, factor: f64) -> Vector {
            Vector { x: self.x * factor, y: self.y * factor }
        }

        fn __add__(&self, other: &Vector) -> Vector {
            Vector { x: self.x + other.x, y: self.y + other.y }
        }

        fn __repr__(&self) -> String {
            format!("Vector({:?}, {:?})", self.x, self.y)
        }

        fn __richcmp__(&self, other: &Vector, op: CompareOp) -> PyResult<bool> {
            match op {
                CompareOp::Eq => Ok(self.x == other.x && self.y == other.y),
                CompareOp::Ne => Ok(self.x != other.x || self.y != other.y),
                _ => Err(PyErr::new(Exc::TypeError, "vectors are not ordered")),
            }
        }
    }
}
```

The struct is plain Rattle. `pyclass!` wraps it: `#[new]` is the constructor, `#[getter]` makes a property, and
names like `__add__` are Python's special methods. Build again:

<!-- run -->
```sh
python3 ../pyttle/tools/pyext.py build greeter
```

<!-- session: greeter -->
```pycon
>>> import greeter
>>> greeter.word_counts("to be or not to be")
{'be': 2, 'not': 1, 'or': 1, 'to': 2}
>>> greeter.largest(1, 2.5, 2)
2.5
>>> greeter.largest()
Traceback (most recent call last):
  ...
ValueError: largest() needs at least one value
>>> v = greeter.Vector(3.0, 4.0)
>>> v.length
5.0
>>> v.scaled(2.0) + greeter.Vector(1.0)
Vector(7.0, 8.0)
>>> v == greeter.Vector(3.0, y=4.0), v != v
(True, False)
>>> v < v
Traceback (most recent call last):
  ...
TypeError: vectors are not ordered
>>> class Arrow(greeter.Vector):
...     pass
>>> Arrow(1.0).scaled(3.0), greeter.VERSION
(Vector(3.0, 0.0), '1.0')
```

## 6. A test

Put tests beside the crate's `src` folder, for example `greeter/test_greeter.py`:

<!-- file: greeter/test_greeter.py -->
```python
import pytest

import greeter


def test_greet():
    assert greeter.greet("you") == "Hello, you!"


def test_vectors_do_not_take_nan():
    with pytest.raises(ValueError, match="must not be NaN"):
        greeter.Vector(float("nan"))
```

<!-- run -->
```sh
python3 ../pyttle/tools/pyext.py test greeter
```

This builds the module, runs the crate's tests, and then checks that the file uses nothing outside Python's stable
ABI and also imports on every other Python from 3.11 to 3.15 that you have.

## 7. The Rattle backend

So far rustc compiled your module. The Rattle compiler takes the same files. It is not distributed as a binary, and
bootstrapping it takes hours: [Building](building.md#the-rattle-backend) has the steps. Once you have it, name it and
its standard library:

```sh
export RATTLE=/path/to/rattle/build/rattle RATTLE_STD=/path/to/rattle-std
```

<!-- run: rattle -->
```sh
python3 ../pyttle/tools/pyext.py test greeter --backend rattle
PYTHONPATH=build/py/rattle python3 -c 'import greeter; print(greeter.greet("Rattle"))'
```

The module is now `build/py/rattle/greeter.abi3.so`.

## 8. Give it to others

So far the module works in this folder, for you. To install it like any other package, or to give it to someone without a
compiler, it needs a `pyproject.toml`, and the command `pyttle` makes a wheel of it: [Packaging](packaging.md). `pyttle new`
starts a project that has all of this from the beginning.

## Where to go next

- [Packaging](packaging.md): `pip install`, wheels, and what is in them.
- The [examples](../examples/README.md): six small modules to read and run.
- The [guide](guide/README.md), one page per topic.
- [Building](building.md): release builds, the manifest, all tools and environment variables.
