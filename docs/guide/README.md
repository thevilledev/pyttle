# The pyttle guide

One page per topic. The [tutorial](../getting-started.md) is the better start if you have not built a module yet.

| Page | What it covers |
|---|---|
| [Functions and arguments](functions.md) | `pyfunctions!`, defaults, `*args` and `**kwargs`, signatures, argument errors |
| [Classes](classes.md) | `pyclass!`, `pymethods!`, properties, special methods, mutable classes, subclassing |
| [Errors](errors.md) | raising exceptions, your own exception classes and error types, warnings, panics |
| [Conversions](conversions.md) | which Rattle type takes and gives which Python type; working with Python objects |
| [Buffers and NumPy](buffers.md) | arrays in and out without copies |
| [The GIL and threads](threads.md) | releasing the GIL, Ctrl-C, threads of your own, nesting depth and stack, free-threaded Python |
| [Memory and garbage collection](memory.md) | who owns what, reference cycles, checked mode |

The Rattle code of each page is compiled, and its Python sessions are run, by `tests/docs/test_docs.py` on both
backends.

To have a part of your code proved correct, see [Verified cores](../verified.md).

For what is behind it, see [Architecture](../architecture.md); for the tools, [Building](../building.md). The doc
comments in `crates/pyttle/src` describe every public item.
