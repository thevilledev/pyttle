# Memory and garbage collection

Who owns what, which reference cycles are collected, and how to check a module for mistakes. The Rattle blocks are
one module, `memory` (see the [note on the first guide page](functions.md)).

## Ownership

An instance of a native class is a Python object with a pointer to your Rattle value, which is boxed. The value is
dropped when the object's reference count reaches zero, so `Drop` runs at a predictable time, on the thread that let go of
the last reference.

A `PyObject` in Rattle code owns one reference and gives it back when dropped. Hold it only where the GIL is
held; the compiler sees to that, since `PyObject` is not `Send`.

A `PyShared` is the reference for a value that other threads can reach, such as that of a class. It is `Send` and `Sync`,
and gives out its object for a token: `shared.get(py)`. It may be dropped anywhere, also without the GIL; the object is then
released a little later. In a class, `PyObject` works too, but only in modules for Python with a GIL.

<!-- module: memory -->
```rust
use pyttle::{ObjCell, PyModule, PyObject, PyResult, PyShared, Python, pyclass, pyfunctions, pymodule};
use std::sync::atomic::{AtomicI64, Ordering};
use std::sync::{Mutex, PoisonError};

static OPEN: AtomicI64 = AtomicI64::new(0);

/// A resource that counts how many of its kind are open.
pub struct Handle {
    name: String,
}

impl Drop for Handle {
    fn drop(&mut self) {
        OPEN.fetch_sub(1, Ordering::Relaxed);
    }
}

pyclass! {
    mod handle_glue;
    /// An open resource. It is closed when the last reference to it goes away.
    class Handle("memory.Handle", dict, weakref) {
        #[new]
        fn new(name: String) -> PyResult<Handle> {
            OPEN.fetch_add(1, Ordering::Relaxed);
            Ok(Handle { name })
        }

        #[getter]
        fn name(&self) -> String {
            self.name.clone()
        }
    }
}
```

<!-- session: memory -->
```pycon
>>> import memory, gc
>>> handle = memory.Handle("a")
>>> memory.open_handles()
1
>>> del handle
>>> memory.open_handles()
0
```

## Reference cycles

CPython's garbage collector finds cycles among the objects it tracks. For a native class that depends on the
flag `dict`:

With `dict`, the class is a GC type. The collector visits the instance's `__dict__` and its type, so a cycle
through an attribute is collected:

<!-- session: memory -->
```pycon
>>> handle = memory.Handle("b")
>>> handle.me = handle
>>> del handle
>>> memory.open_handles()
1
>>> _ = gc.collect()
>>> memory.open_handles()
0
```

Without `dict`, instances are not tracked.

**A `PyObject` or `PyShared` inside your Rattle value is not visited**, with or without `dict`. If it leads back to the
instance, the cycle is never freed: there is no counterpart of `__traverse__` and `__clear__`. So keep Rattle data
in your values. Where one must hold a Python object, such as a callback, offer a way to let go of it:

<!-- module: memory -->
```rust
pub struct Button {
    callback: Mutex<Option<PyShared>>,
}

pyclass! {
    mod button_glue;
    /// Calls a function when pressed. A callback that refers to the button keeps both alive until `close`.
    class Button("memory.Button") {
        #[new]
        fn new(callback: PyShared) -> PyResult<Button> {
            Ok(Button { callback: Mutex::new(Some(callback)) })
        }

        fn press(&self, py: Python) -> PyResult<PyObject> {
            // Another reference, so that the lock is not held while Python code runs: the callback may call `close`.
            let callback = self.callback.lock().unwrap_or_else(PoisonError::into_inner).as_ref().map(|it| it.get(py).clone());
            callback.map_or(Ok(py.none()), |callback| callback.call0())
        }

        fn close(&self) {
            let callback = self.callback.lock().unwrap_or_else(PoisonError::into_inner).take();
            drop(callback); // may run Python code, so again not while the lock is held
        }
    }
}
```

<!-- session: memory -->
```pycon
>>> button = memory.Button(lambda: button.close())
>>> button.press(), button.press()
(None, None)
```

## Objects kept for the life of the process

A static `ObjCell` holds one Python object, made when it is first needed. If several threads need it first at the same
moment, each may make one, and all get the one that was stored first. Class objects and exception classes are
kept the same way, and are never freed; nor are the docstrings and method tables that CPython points into.

<!-- module: memory -->
```rust
static PATTERN: ObjCell = ObjCell::new();

fn make_pattern(py: Python) -> PyResult<PyObject> {
    py.import(c"re")?.call_method1(c"compile", r"\d+")
}

pyfunctions! {
    mod memory_fns;

    fn open_handles() -> i64 {
        OPEN.load(Ordering::Relaxed)
    }

    /// The numbers in a text, found with a compiled `re` pattern that is made once.
    fn numbers(py: Python, text: &str) -> PyResult<PyObject> {
        PATTERN.get_or_try_init(py, make_pattern)?.call_method1(c"findall", text)
    }
}

fn memory_init(_py: Python, module: &PyModule) -> PyResult<()> {
    module.add_class::<Handle>()?;
    module.add_class::<Button>()?;
    memory_fns::register(module)
}

pymodule!(PyInit_memory, "memory", "The code of the memory page.", memory_init);
```

<!-- session: memory -->
```pycon
>>> memory.numbers("3 of 12")
['3', '12']
```

## Checked mode

With `PYTTLE_CHECKED=1` in the environment when the module is imported, pyttle checks at run time that

- a call returns a result or sets an exception, never both or neither;
- the GIL is held where it is needed (on free-threaded Python: the thread is attached);
- reference counts are plausible before they are decremented (not on free-threaded Python, where several threads change
  them at once).

This finds mistakes in code that uses `unsafe` or the C API. `python3 tools/pyext.py test CRATE --checked` runs a
suite this way.
