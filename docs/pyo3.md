# pyttle and PyO3

pyttle borrows PyO3's ideas, not its code, and covers a small part of what PyO3 does. This page is for readers who
know PyO3.

## What maps to what

| PyO3 | pyttle |
|---|---|
| Procedural macros: `#[pyfunction]`, `#[pyclass]`, `#[pymethods]` | `macro_rules!` macros: `pyfunctions!`, `pyclass!`, `pymethods!`. Each invocation names a glue module, and holds at most 40 items and 32 KiB. |
| `#[pymodule] fn name(m)` | `pymodule!(PyInit_name, "name", "doc", init)`; the init symbol is written out, since identifiers cannot be pasted. |
| `m.add_function(wrap_pyfunction!(f, m)?)` | `glue::register(module)?` adds the whole group. |
| `#[pyo3(signature = (a, b=1, *args, c, **kwargs))]` | Defaults, `VarArgs` and `VarKwargs` in the parameter list. Every parameter is positional or keyword; those after `VarArgs` are keyword-only. No `/`. |
| `#[pyo3(name = "...")]` | Only raw identifiers for Rust keywords: `r#type` is `type`. |
| `#[new]`, `#[getter]`, `#[setter]`, `#[staticmethod]`, `#[classmethod]` | the same markers |
| `#[pyo3(get, set)]` on fields | write the getter and setter |
| `#[pyclass(frozen, subclass, weakref, dict)]` | flags `subclass`, `weakref`, `dict`; classes are frozen unless they have `mutable` |
| `PyRef<T>`, `PyRefMut<T>` | the same, for mutable classes; `&T` for frozen ones |
| `Python<'py>`, `Bound<'py, T>`, `Py<T>` | `Python` (zero-size, no lifetime), `&PyObject` (borrowed), `PyObject` (owned) |
| `py.detach` / `py.allow_threads` | `py.allow_threads` |
| `PyErr`, `PyResult`, `create_exception!` | `PyErr`, `PyResult`, a static `ExcCell` |
| `FromPyObject`, `IntoPyObject` | the same names, simpler signatures; no derive |
| `GILOnceCell`, `PyOnceLock` | `ObjCell` |
| `PyBuffer<T>`; `numpy` (`rust-numpy`) | `PyBuffer<T>`, `PyBufferMut<T>`, `RawBuffer`, `NativeArray`, all over the buffer protocol |
| `abi3-py311` feature | always: the limited API of 3.11 |
| maturin, setuptools-rust | `tools/pyext.py` makes the `.abi3.so`; there is no wheel or `pyproject.toml` support |

## What is missing or different

| Topic | pyttle |
|---|---|
| Panics | No `PanicException`. A panic aborts the interpreter; code must return errors. |
| Argument errors | Four texts of its own instead of CPython's ([Functions](guide/functions.md#results-and-errors)). |
| Garbage collection | Only for classes with the flag `dict`, through the instance's `__dict__`. No `__traverse__` / `__clear__`, so a value should not own Python objects that lead back to it. |
| Native class inheritance (`extends = ..`) | Not supported. Python subclasses of native classes work. |
| Slots | `__repr__`, `__str__`, `__hash__` and `__richcmp__` are native slots. The other special methods go through CPython's slot wrappers, one lookup more per call. |
| Enums as classes, `#[pyo3(get, set)]`, derives | Not supported. |
| `Python::attach` / `with_gil` from any thread | Threads that Rattle starts never touch Python. The GIL can be released and taken back by the thread that holds it. |
| async, coroutines | Not supported. |
| The CPython API | 134 functions of the limited API, listed in `crates/pyttle/api/api.txt`. No data symbols and no variadic functions; a C shim of 17 functions does what needs them. |
| Interpreters | CPython 3.11 to 3.15 with the GIL (the Rattle build: not 3.14.0). No free-threaded build, no `abi3t`, no sub-interpreters (single-phase init), no PyPy. |
| Platforms | Linux on x86-64. |
| Safety | PyO3 ties references to the GIL with lifetimes. Here the token has no lifetime; `PyObject` and `Python` are not `Send`, which keeps them out of `allow_threads`. |
