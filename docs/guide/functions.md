# Functions and arguments

`pyfunctions!` turns Rattle functions into Python functions. This page covers what it accepts, how arguments
are bound, and what the Python side sees.

The Rattle blocks on this page are one module, `functions`; a crate root also starts with the six lines that
the [tutorial](../getting-started.md#2-the-first-function) explains. The test suite builds every page of this
guide and runs its Python sessions.

## A group of functions

<!-- module: functions -->
```rust
use pyttle::{PyModule, PyObject, PyResult, Python, VarArgs, VarKwargs, pyfunctions, pymodule};

pyfunctions! {
    mod basic_fns;

    /// Repeats a text.
    fn repeat(text: &str, times: usize = 2, separator: &str = " ") -> String {
        vec![text; times].join(separator)
    }

    /// Runs `function()` once for each of `count` calls.
    fn call_often(py: Python, function: &PyObject, count: u32 = 3) -> PyResult<PyObject> {
        let mut last = py.none();
        for _ in 0..count {
            last = function.call0()?;
        }
        Ok(last)
    }
}
```

- `mod basic_fns;` names a *glue module* that the macro writes: one `extern "C"` entry point per function, and
  `basic_fns::register(&module)`, which adds the group to a module. Pick any free name.
- The functions themselves are written out unchanged. They stay ordinary Rattle functions that the rest of the
  crate can call.
- Doc comments become `__doc__`.
- A parameter of type `Python` is the *token*, proof that this thread may use Python objects: it holds the interpreter
  lock (the GIL), where there is one. It takes no Python argument and may stand anywhere in the list.

<!-- session: functions -->
```pycon
>>> import functions, inspect
>>> functions.repeat("tick")
'tick tick'
>>> functions.repeat("tick", separator="-", times=3)
'tick-tick-tick'
>>> functions.call_often(lambda: 7)
7
>>> functions.repeat.__doc__
'Repeats a text.'
>>> print(inspect.signature(functions.repeat), inspect.signature(functions.call_often))
(text, times=2, separator=' ') (function, count=3)
```

The grammar, for reference:

```text
pyfunctions! { mod GLUE; FUNCTION* }
FUNCTION := DOC* VIS fn NAME ( PARAM,* ) [-> TYPE] BLOCK
PARAM    := NAME : TYPE [= DEFAULT]
```

Parameters are plain names: write `let mut x = x;` in the body where Rust would take `mut x: T`.

## Arguments

Every parameter can be given by position or by keyword. The types a parameter can have are listed in
[Conversions](conversions.md).

**Defaults** are any expression. It is evaluated only when the argument is left out, and may use the
parameters before it.

**`VarArgs`** is Python's `*args`: it takes the positional arguments that are left over, and the parameters
after it can only be passed by keyword. **`VarKwargs`** is `**kwargs`: the keywords that name no parameter.
Both wrap a fresh tuple or dict (`args.0`, `kwargs.0`), empty when nothing is left over.

There is no marker for positional-only parameters, and none for keyword-only ones apart from `VarArgs`.

<!-- module: functions -->
```rust
pyfunctions! {
    mod more_fns;

    /// The sum of the values, scaled.
    fn total(values: VarArgs, scale: f64 = 1.0) -> PyResult<f64> {
        let mut sum = 0.0;
        for item in values.0.as_object().iter()? {
            sum += item?.extract::<f64>()?;
        }
        Ok(sum * scale)
    }

    /// The names of the options that are set.
    fn options(flags: VarKwargs) -> PyResult<Vec<String>> {
        let mut names = Vec::new();
        for (name, value) in flags.0.items()? {
            if value.is_true()? {
                names.push(name.extract::<String>()?);
            }
        }
        Ok(names)
    }

    fn window(start: i64, stop: i64 = start + 10) -> (i64, i64) {
        (start, stop)
    }

    /// `type` and `in` are keywords in Rust: raw identifiers lose their `r#` in Python.
    fn r#type(r#in: &PyObject) -> PyObject {
        r#in.get_type()
    }
}
```

<!-- session: functions -->
```pycon
>>> functions.total(1, 2.5, 3), functions.total(1, 2, scale=10)
(6.5, 30.0)
>>> functions.options(fast=True, quiet=False, deep=1)
['fast', 'deep']
>>> functions.window(5), functions.window(5, 6)
((5, 15), (5, 6))
>>> functions.type(3)
<class 'int'>
```

## Results and errors

The return type is a value of any [convertible type](conversions.md), or a `Result` of one: `PyResult<T>`, or
`Result<T, E>` with your own `E: Into<PyErr>`. An `Err` is raised as a Python exception; see
[Errors](errors.md).

A call that does not fit the signature raises `TypeError`. The four texts are pyttle's own (CPython words
them differently for functions written in Python). The `TypeError` of a conversion names the argument; other
errors, such as the `OverflowError` of an integer that is too large, pass unchanged.

<!-- session: functions -->
```pycon
>>> functions.repeat()
Traceback (most recent call last):
  ...
TypeError: repeat() missing required argument 'text'
>>> functions.repeat("a", 2, "", 4)
Traceback (most recent call last):
  ...
TypeError: repeat() takes at most 3 positional arguments (4 given)
>>> functions.repeat("a", time=2)
Traceback (most recent call last):
  ...
TypeError: repeat() got an unexpected keyword argument 'time'
>>> functions.repeat("a", text="b")
Traceback (most recent call last):
  ...
TypeError: repeat() got multiple values for argument 'text'
>>> functions.repeat(5)
Traceback (most recent call last):
  ...
TypeError: argument 'text': expected str, got int
```

## Signatures

Every function gets a `__text_signature__`, so `help()` and `inspect.signature` work. A default is shown as
Python where its Rust text has an obvious spelling: numbers, plain strings, `None`, `true` and `false`,
`Some(x)`. Any other default is shown as `...`:

<!-- session: functions -->
```pycon
>>> print(inspect.signature(functions.total), inspect.signature(functions.window))
(*values, scale=1.0) (start, stop=Ellipsis)
```

A function gets no signature if its parameters cannot be spelled in Python: a required parameter after one
with a default (which the binder accepts), or a parameter named after a Python keyword, like `in` above.

## Registering

The module's init function calls `register` of each group. It can add constants too: `module.add` takes any
convertible value.

<!-- module: functions -->
```rust
fn functions_init(_py: Python, module: &PyModule) -> PyResult<()> {
    basic_fns::register(module)?;
    more_fns::register(module)?;
    module.add(c"LIMIT", 100i64)
}

pymodule!(PyInit_functions, "functions", "The code of the functions page.", functions_init);
```

`pymodule!` takes the init symbol (`PyInit_` and the module name; Rattle's macros cannot paste identifiers), the
name, the docstring and the init function.

## Limits

One invocation holds at most 40 functions and 32 KiB of source, because the macro re-reads what it has gathered
at each step. `python3 tools/pyext.py check-macros CRATE` checks this. Split larger groups over several
invocations with different glue modules, as above.
