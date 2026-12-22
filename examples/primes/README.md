# primes: threads and the GIL

Three ways to count primes, which differ in what the rest of the Python process can do meanwhile.

What to look at in [`src/lib.rt`](src/lib.rt):

- `count` releases the GIL with `py.allow_threads`. Other Python threads run, and several can be inside `count` at once.
- `count_holding` keeps the GIL, so other threads wait. It calls `check_signals` regularly, which is what lets Ctrl-C
  end it.
- `count_parallel` starts native threads. They compute on plain numbers and never touch Python.

```sh
python3 tools/pyext.py build primes --release
PYTHONPATH=build/py/shadow python3 examples/primes/demo.py
```

[`demo.py`](demo.py) prints:

<!-- output -->
```text
one call: 9592 primes
4 Python threads, GIL held: 9592 primes
4 Python threads, GIL released: 9592 primes
4 native threads: 9592 primes
```

Run it with `--time` for larger numbers and the time each way takes. If the machine has free cores, the last two
ways are the faster ones. On [free-threaded Python](../../docs/guide/threads.md#free-threaded-python) there is no GIL to
hold, and the second way is as fast as they are.

More: [The GIL and threads](../../docs/guide/threads.md).
