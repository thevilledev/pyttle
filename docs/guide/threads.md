# The GIL and threads

A Python function holds the interpreter lock (the GIL) while it runs, so other Python threads wait. This page
shows how to let them run, how to stay interruptible, and what limits nested calls have. The Rattle blocks are one
module, `threads` (see the [note on the first guide page](functions.md)).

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
  for the caller to avoid.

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

fn threads_init(_py: Python, module: &PyModule) -> PyResult<()> {
    gil_fns::register(module)?;
    signal_fns::register(module)
}

pymodule!(PyInit_threads, "threads", "The code of the threads page.", threads_init);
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

## Not supported

- The free-threaded build of CPython: the import raises `ImportError`.
- Sub-interpreters: modules use single-phase initialization and keep their classes in statics.
