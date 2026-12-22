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
| `Python<'py>`, `Bound<'py, T>`, `Py<T>` | `Python` (zero-size, no lifetime), `&PyObject` (borrowed), `PyObject` (owned), `PyShared` (owned, `Send` and `Sync`, for the values of classes) |
| `py.detach` / `py.allow_threads` | `py.allow_threads` |
| `PyErr`, `PyResult`, `create_exception!` | `PyErr`, `PyResult`, a static `ExcCell` |
| `FromPyObject`, `IntoPyObject` | the same names, simpler signatures; no derive |
| `GILOnceCell`, `PyOnceLock` | `ObjCell` |
| `PyBuffer<T>`; `numpy` (`rust-numpy`) | `PyBuffer<T>`, `PyBufferMut<T>`, `RawBuffer`, `NativeArray`, all over the buffer protocol |
| `abi3-py311` feature | the default: the limited API of 3.11. `--abi abi3t` for free-threaded builds from 3.15 on; nothing for one version only |
| `#[pymodule(gil_used = false)]` | `pymodule!(.., gil_used = false)`. That is the default too, but a crate with `unsafe` code or C files has to say it |
| Classes are `Send + Sync`, or `#[pyclass(unsendable)]` | `Send + Sync` for `abi3t`, any type for `abi3`; no `unsendable` |
| `maturin new`, `develop`, `build` | `pyttle new`, `develop`, `build` ([Packaging](packaging.md)) |
| `build-backend = "maturin"`, `[tool.maturin]` | `build-backend = "pyttle"`, `[tool.pyttle]`: `crate`, `backend`, `package`. Metadata comes from `[project]` only, never from the crate |
| `maturin publish`, `auditwheel` repair, `generate-ci`, SBOMs, cross-compiling | nothing of the kind; the manylinux tag is derived, but no libraries are bundled |

## What is missing or different

| Topic | pyttle |
|---|---|
| Panics | No `PanicException`. A panic aborts the interpreter; code must return errors. |
| Argument errors | Four texts of its own instead of CPython's ([Functions](guide/functions.md#results-and-errors)). |
| Garbage collection | Only for classes with the flag `dict`, through the instance's `__dict__`. No `__traverse__` / `__clear__`, so a value should not own Python objects that lead back to it. |
| Native class inheritance (`extends = ..`) | Not supported. Python subclasses of native classes work. |
| Slots | `__repr__`, `__str__`, `__hash__` and `__richcmp__` are native slots. The other special methods go through CPython's slot wrappers, one lookup more per call. |
| Enums as classes, `#[pyo3(get, set)]`, derives | Not supported. |
| `Python::attach` / `with_gil` from any thread | Threads that Rattle starts never touch Python. A thread that Python called can detach and attach again. |
| async, coroutines | Not supported. |
| The CPython API | 134 functions of the limited API, listed in `crates/pyttle/api/api.txt`, and 6 more for `abi3t`. No data symbols and no variadic functions; a C shim of 18 functions does what needs them. |
| Interpreters | CPython 3.11 to 3.15 with the GIL (the Rattle build: not 3.14.0), and 3.15 free-threaded. Not 3.13t and 3.14t, which PyO3 supports; no sub-interpreters, no PyPy. |
| Free-threaded Python | No critical sections for authors, and `ObjCell` may run its function more than once when threads race. Object arrays (`dtype=object`) are refused. |
| Platforms | Linux on x86-64. |
| Safety | PyO3 ties references to the GIL with lifetimes. Here the token has no lifetime; `PyObject` and `Python` are not `Send`, which keeps them out of `allow_threads`. Both leave it to you that nobody writes to an array while you read it. |
