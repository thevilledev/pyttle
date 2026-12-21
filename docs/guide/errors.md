# Errors

A Rattle function reports failure by returning `Err`, and pyttle raises it as a Python exception. The Rattle
blocks on this page are one module, `errors` (see the [note on the first guide page](functions.md)).

## Raising an exception

`PyErr` is a Python exception: either one that is not raised yet (a class and a message), or one taken from the
interpreter. `PyResult<T>` is `Result<T, PyErr>`.

<!-- module: errors -->
```rust
use pyttle::{Exc, ExcCell, PyErr, PyModule, PyObject, PyResult, Python, err, pyfunctions, pymodule};
use std::num::ParseIntError;

/// An exception class of this module's own.
static EMPTY_ERROR: ExcCell = ExcCell::new();

pyfunctions! {
    mod error_fns;

    fn check_age(age: i64) -> PyResult<i64> {
        if age < 0 {
            return Err(PyErr::new(Exc::ValueError, format!("age must not be negative, got {}", age)));
        }
        Ok(age)
    }

    fn first(items: Vec<i64>) -> PyResult<i64> {
        items.first().copied().ok_or_else(|| EMPTY_ERROR.err("no items"))
    }

    fn old_name(py: Python) -> PyResult<()> {
        err::warn(py, Exc::DeprecationWarning, "old_name() is deprecated", 1)
    }
}
```

- `Exc` names 33 builtin exception and warning classes. `PyErr::value_error("..")`, `type_error`, `index_error`,
  `key_error`, `runtime_error`, `overflow_error` and a few more are shorthands.
- **Your own class** lives in a static `ExcCell`. The init function creates it (at the [end of this
  page](#registering)) and `CELL.err("text")` makes an error of it.
- `err::warn` issues a warning. It returns `Err` when the user has turned that warning into an error, so pass
  the result on.

<!-- session: errors -->
```pycon
>>> import errors, warnings
>>> errors.check_age(-1)
Traceback (most recent call last):
  ...
ValueError: age must not be negative, got -1
>>> errors.first([])
Traceback (most recent call last):
  ...
errors.EmptyError: no items
>>> issubclass(errors.EmptyError, LookupError)
True
>>> with warnings.catch_warnings(record=True) as caught:
...     warnings.simplefilter("always")
...     errors.old_name()
>>> caught[0].category.__name__, str(caught[0].message)
('DeprecationWarning', 'old_name() is deprecated')
```

## Errors of the standard library

These convert with `?` in a function that returns `PyResult`:

| Rattle error | Python exception |
|---|---|
| `io::Error` with an OS error number | the `OSError` subclass for it, with `errno`: a missing file raises `FileNotFoundError` |
| `io::Error` without one | by its kind: `FileNotFoundError`, `PermissionError`, `FileExistsError`, `EOFError`, `ValueError`, `MemoryError`, else `OSError` |
| `ParseIntError`, `ParseFloatError`, `Utf8Error`, `FromUtf8Error`, `NulError` | `ValueError` |
| `TryReserveError` | `MemoryError` |

## A crate's own error type

Functions, methods, `#[new]`, setters and `__hash__` may return `Result<T, E>` for any `E: Into<PyErr>`. So a
crate can keep one error type of its own and say once how it looks in Python:

<!-- module: errors -->
```rust
pub enum Fail {
    Parse(ParseIntError),
    TooLong(usize),
    Python(PyErr),
}

impl From<ParseIntError> for Fail {
    fn from(error: ParseIntError) -> Fail {
        Fail::Parse(error)
    }
}

impl From<PyErr> for Fail {
    fn from(error: PyErr) -> Fail {
        Fail::Python(error)
    }
}

impl From<Fail> for PyErr {
    fn from(fail: Fail) -> PyErr {
        match fail {
            Fail::Parse(error) => PyErr::value_error(format!("not a number: {}", error)),
            Fail::TooLong(length) => PyErr::overflow_error(format!("{} digits are too many", length)),
            Fail::Python(error) => error,
        }
    }
}

pyfunctions! {
    mod fail_fns;

    fn parse(text: &str) -> Result<i64, Fail> {
        if text.len() > 9 {
            return Err(Fail::TooLong(text.len()));
        }
        Ok(text.parse::<i64>()?)
    }

    /// Calls `function()` and parses what it returns.
    fn parse_from(function: &PyObject) -> Result<i64, Fail> {
        let text = function.call0()?.extract::<String>()?;
        parse(&text)
    }
}
```

<!-- session: errors -->
```pycon
>>> errors.parse("12")
12
>>> errors.parse("twelve")
Traceback (most recent call last):
  ...
ValueError: not a number: invalid digit found in string
>>> errors.parse("1234567890")
Traceback (most recent call last):
  ...
OverflowError: 10 digits are too many
```

The type must be local to the crate that converts it. A binding crate cannot write
`impl From<other::Error> for PyErr`, because neither side is its own; wrap the foreign error in an enum like
`Fail`.

## Exceptions that come from Python

An exception raised by Python code that you call arrives as `Err(PyErr)`. Returned with `?` it goes on
unchanged, traceback included.

<!-- session: errors -->
```pycon
>>> errors.parse_from(lambda: {}["missing"])
Traceback (most recent call last):
  ...
KeyError: 'missing'
```

To look at one instead, use `error.is_instance_of(py, Exc::KeyError)`, `error.matches(py, &class)` and
`error.message(py)`. `error.with_cause(py, other)` sets `__cause__`, as `raise .. from ..` does.
`PyErr::fetch`, `restore` and `occurred` are the primitives underneath, for code that calls the C API itself.

## Panics

A panic ends the interpreter. There is no `PanicException`: the Rattle build dies with SIGILL, the rustc build
with SIGABRT. So does an allocation that fails: `Vec::push` and `vec![0; n]` abort when memory runs out.

pyttle itself never panics on anything Python can pass. Your code should keep to that too: check arguments
where they come in, use `get` and `checked_add` where a value comes from the caller, `try_reserve` for sizes that
the caller chooses, and return errors. `tools/lint_rt.py` flags the explicit ways to panic (`unwrap`, `expect`,
`panic!`, `assert!`), not indexing or arithmetic.

`tools/pyext.py test` runs each test file in its own process and reports status 132 (SIGILL) as a Rattle panic and
133 (SIGTRAP) as a stack overflow. Run your scripts with `python3 -X faulthandler` to see where one happened.

## Registering

<!-- module: errors -->
```rust
fn errors_init(py: Python, module: &PyModule) -> PyResult<()> {
    let class = EMPTY_ERROR.create(py, c"errors.EmptyError", c"There was nothing to take.", Exc::LookupError)?;
    module.add(c"EmptyError", class)?;
    error_fns::register(module)?;
    fail_fns::register(module)
}

pymodule!(PyInit_errors, "errors", "The code of the errors page.", errors_init);
```
