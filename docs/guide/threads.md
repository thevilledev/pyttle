# The GIL and threads

A Python function holds the interpreter lock (the GIL) while it runs, so other Python threads wait. This page
shows how to let them run, how to stay interruptible, what limits nested calls have, and what changes on
[free-threaded Python](#free-threaded-python), which has no such lock. The Rattle blocks are one module, `threads` (see the
[note on the first guide page](functions.md)).

## Releasing the GIL

`py.allow_threads(closure)` releases the GIL, runs the closure and takes the GIL back.

<!-- module: threads -->
```rust
use pyttle::{PyBuffer, PyErr, PyModule, PyObject, PyResult, Python, callback, pyfunctions, pymodule};

pyfunctions! {
    mod gil_fns;

    /// The sum of the squares, computed without the GIL.
    fn squares(py: Python, values: PyBuffer<f64>) -> f64 {
        let data = values.as_slice();
        py.allow_threads(|| data.iter().map(|value| value * value).sum())
    }

    /// The same on two threads.
    fn squares_twice(py: Python, values: PyBuffer<f64>) -> PyResult<f64> {
        let data = values.as_slice();
        let (left, right) = data.split_at(data.len() / 2);
        let halves = [left.to_vec(), right.to_vec()];
        py.allow_threads(|| on_threads(halves)).ok_or_else(|| PyErr::runtime_error("a thread failed"))
    }
}

fn on_threads(parts: [Vec<f64>; 2]) -> Option<f64> {
    let mut running = Vec::new();
    for part in parts {
        running.push(std::thread::Builder::new().spawn(move || part.iter().map(|value| value * value).sum::<f64>()).ok()?);
    }
    let mut total = 0.0;
    for thread in running {
        total += thread.join().ok()?;
    }
    Some(total)
}
```

- The closure and its result must be `Send`. No Python object, token, buffer or error is, so code that would touch
  Python without the GIL does not compile. Take slices and copy numbers out first, as above.
- **Threads you start must not touch Python.** They compute on plain Rattle data; the thread that Python called
  waits for them, best without the GIL. There is no `with_gil` for a thread that Python did not call.
- Another Python thread may write to an array while you read it without the GIL, exactly as with NumPy. That is
  for the caller to avoid; [Buffers](buffers.md#arrays-that-change) says what can happen, and how to take a copy.

<!-- session: threads -->
```pycon
>>> import threads, array
>>> from concurrent.futures import ThreadPoolExecutor
>>> data = array.array("d", range(1000))
>>> threads.squares(data) == threads.squares_twice(data) == sum(x * x for x in range(1000))
True
>>> with ThreadPoolExecutor(4) as pool:
...     len(set(pool.map(threads.squares, [data] * 20)))
1
```

[`examples/primes`](../../examples/primes/README.md) compares the variants.

## Ctrl-C

Signal handlers run when the interpreter gets to them, so a native loop that keeps the GIL cannot be interrupted.
Call `py.check_signals()?` now and then: it runs pending handlers, and returns their exception
(`KeyboardInterrupt` for Ctrl-C).

<!-- module: threads -->
```rust
pyfunctions! {
    mod signal_fns;

    /// Runs `steps` steps of a computation that can be interrupted.
    fn work(py: Python, steps: u64) -> PyResult<u64> {
        let mut state = 1u64;
        for step in 0..steps {
            if step % 4096 == 0 {
                py.check_signals()?;
            }
            state = state.wrapping_mul(6364136223846793005).wrapping_add(step);
        }
        Ok(state)
    }

    /// Calls `function(depth - 1)` until depth is 0: Python and native code in turn.
    fn descend(function: &PyObject, depth: u64) -> PyResult<PyObject> {
        if depth == 0 { Ok(function.py().none()) } else { function.call1(depth - 1) }
    }

    /// Sets how deep native calls may nest, for all threads; returns the previous limit.
    fn set_depth(limit: usize) -> usize {
        callback::set_depth_limit(limit)
    }
}

```

## Nested calls and the stack

Python can call native code that calls Python that calls native code, and so on. On the Rattle backend, the native
code runs on a stack of its own, 16 MiB per thread that enters it, of which 4 MiB is kept for C code called from
Rattle. `stack` and `foreign_stack` in `rattle.toml` change the sizes. On the rustc backend it is the thread's
ordinary C stack.

Every entry point counts itself in a per-thread counter. Past 2,000 nested native calls
(`callback::DEFAULT_DEPTH_LIMIT`), a call raises `RecursionError` instead of overflowing the stack:

<!-- session: threads -->
```pycon
>>> def down(depth):
...     return threads.descend(down, depth)
>>> down(50)
>>> before = threads.set_depth(20)
>>> down(50)
Traceback (most recent call last):
  ...
RecursionError: maximum nesting depth of native calls exceeded (20)
>>> before, threads.set_depth(before)
(2000, 20)
```

The guard matters on Python 3.11 with a high `sys.setrecursionlimit`; without it, such a chain overflows the
stack at 7,000 to 11,000 levels. Python 3.12 and 3.13 stop at about 5,000 levels on their own, 3.14 and later shortly
before the stack is full. It does not protect against recursion inside your own native code.

## Free-threaded Python

The free-threaded build of CPython, `python3.15t`, has no GIL: Python threads run at the same time, also inside your
functions and on one object. pyttle supports it from 3.15 on, with a build of its own:

```sh
python3.15t tools/pyext.py build threads            # -> build/py/shadow-abi3t/threads.abi3t.so
```

The file also runs on the regular CPython 3.15. The usual `.abi3.so` does not run on `python3.15t`; the two can lie side
by side in one folder. [Building](../building.md#the-two-flavors) has the details.

On such a build, `py: Python` means that this thread is *attached* to the interpreter and may use its objects. It no
longer means that no other thread does. `allow_threads` is still right around long computations: it detaches the thread,
and the garbage collector, which stops all attached threads, need not wait for it.

### Classes that many threads use

This class works without a GIL. It counts with an atomic, keeps its data behind a lock, and holds a Python function:

<!-- module: threads -->
```rust
use pyttle::{PyShared, pyclass};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Mutex, PoisonError};

/// Collects numbers and reports the mean of every hundred.
pub struct Collector {
    seen: AtomicU64,
    batch: Mutex<Vec<f64>>,
    report: PyShared,
}

pyclass! {
    mod collector_glue;
    /// Collector(report): calls report(mean) for every hundred numbers added.
    class Collector("threads.Collector") {
        #[new]
        fn new(report: PyShared) -> PyResult<Collector> {
            Ok(Collector { seen: AtomicU64::new(0), batch: Mutex::new(Vec::new()), report })
        }

        #[getter]
        fn seen(&self) -> u64 {
            self.seen.load(Ordering::Relaxed)
        }

        fn add(&self, py: Python, value: f64) -> PyResult<()> {
            self.seen.fetch_add(1, Ordering::Relaxed);
            let full = {
                let mut batch = self.batch.lock().unwrap_or_else(PoisonError::into_inner);
                batch.push(value);
                if batch.len() < 100 { None } else { Some(std::mem::take(&mut *batch)) }
            }; // the lock is released here, before any Python code runs
            if let Some(batch) = full {
                self.report.get(py).call1(batch.iter().sum::<f64>() / 100.0)?;
            }
            Ok(())
        }
    }
}

fn threads_init(_py: Python, module: &PyModule) -> PyResult<()> {
    gil_fns::register(module)?;
    signal_fns::register(module)?;
    module.add_class::<Collector>()
}

pymodule!(PyInit_threads, "threads", "The code of the threads page.", threads_init);
```

<!-- session: threads -->
```pycon
>>> means = []
>>> collector = threads.Collector(means.append)
>>> def work(value):
...     for _ in range(1000):
...         collector.add(value)
>>> with ThreadPoolExecutor(8) as pool:
...     _ = list(pool.map(work, [1.5] * 8))
>>> collector.seen, len(means), set(means)
(8000, 80, {1.5})
```

### What the compiler checks

In the free-threaded build a class must be `Send` and `Sync`: any thread may use its value, several may at once, and any may
drop it. A class that is not does not compile. The error points at the class and names the trait `ThreadSafe`, which every
`Send + Sync` type has. The build for the GIL makes no such demand, so existing classes keep working there.

| Instead of | Write |
|---|---|
| `Cell<i64>` | `AtomicI64` |
| `RefCell<T>` | `Mutex<T>` or `RwLock<T>` |
| `Rc<T>` | `Arc<T>` |
| `PyObject` | `PyShared`: the same reference, which gives out its object for a token: `shared.get(py)` |

These work in both builds. This much holds for all safe Rattle code:

- Two threads never have a `&mut self` of one object, nor one a `&mut self` and another a `&self`. On an instance of a
  `mutable` class, the later call raises `RuntimeError: already borrowed`, as a call that comes back to the object does.
- Python objects are only used by attached threads, and are not freed while you hold them. (One exception, in both builds: a
  `PyObject` in a `thread_local!` is dropped after the thread has left the interpreter. Keep a `PyShared` there.)
- `PyDict::items` and the conversions from `dict` see the dict as it is at one moment. Lists are read item by item, so a
  list that shrinks meanwhile raises `IndexError`; a set that changes size raises `RuntimeError`. Both are what Python
  code gets.

### What is up to you

- **Run no Python code while you hold a lock**: no call, no conversion, no drop of a `PyObject`. That code may need another
  thread, and that one may be waiting for your lock: neither goes on. Take the data out first, as `add` does.
- **Two calls are not one step.** Another thread can come between `collector.seen` and the next line, and between two
  methods of a mutable class. An operation that has to be whole is one method. Threads that share a mutable object need a
  `threading.Lock` around their calls, or a class like the one above, which waits instead of raising.
- **Arrays**: nobody stops another thread from writing to the items while you read them. See
  [Buffers](buffers.md#arrays-that-change).
- **`unsafe` code and C files.** No compiler checks these for threads, and "the GIL is held" is no longer a reason why
  something is sound. pyttle does not build such a crate for free-threaded Python until its `pymodule!` says which it is:

  ```rust
  pymodule!(PyInit_fast, "fast", "..", fast_init, gil_used = false);   // I made sure of it
  pymodule!(PyInit_old, "old", "..", old_init, gil_used = true);       // it needs the GIL
  ```

With `gil_used = true`, Python turns the GIL on when it imports the module, for the whole process, and warns. Its user can
overrule that (`-X gil=0`), so the classes are checked all the same. Without the word, a module declares that it does not
need the GIL: the compiler has checked all there is.

What this gives: the function `count_holding` of [`examples/primes`](../../examples/primes/README.md) never releases the
GIL. On `python3.15t`, four threads on four cores finish the work in about a quarter of the time that one takes; with a GIL,
in the same time. Threads that all use *one* object gain less: they take turns at its reference count, however little they
do with it.

## Not supported

- Free-threaded builds before 3.15: they have no stable ABI. The import raises `ImportError`.
- Sub-interpreters: modules keep their classes in statics.
