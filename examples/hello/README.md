# hello: functions and errors

What to look at in [`src/lib.rt`](src/lib.rt):

- `greet`: a default value, and arguments by position or by keyword.
- `word_counts`: a `BTreeMap` is returned as a `dict`.
- `mean`: `VarArgs` is `*args`; an error raised by hand with `PyErr::new`.
- `parse_config`: an exception class of the module's own (`ExcCell`), and `?` on a standard error, which becomes the
  Python exception that fits.
- `first_line`: an `io::Error` becomes `FileNotFoundError`, and `None` stands for "no such line".
- `hello_init`: what the module contains is decided here.

```sh
python3 tools/pyext.py build hello
PYTHONPATH=build/py/shadow python3 examples/hello/demo.py
```

[`demo.py`](demo.py) prints:

<!-- output -->
```text
Hello, Rattle!
Hello, you?
{'be': 2, 'not': 1, 'or': 1, 'to': 2}
2.5
{'height': 24, 'width': 80}
TypeError: argument 'name': expected str, got int
TypeError: greet() missing required argument 'name'
ValueError: mean of no values
ConfigError: line 1: expected `key = number`
ValueError: invalid digit found in string
FileNotFoundError: [Errno 2] No such file or directory (os error 2)
```

More: [Functions and arguments](../../docs/guide/functions.md), [Errors](../../docs/guide/errors.md).
