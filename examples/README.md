# Examples

Six extension modules, each small enough to read in one sitting. In every folder, `src/lib.rt` is the module,
`demo.py` uses it, `test_*.py` tests it, and the README points out what to look at.

| Example | Shows |
|---|---|
| [hello](hello/README.md) | functions, defaults, `*args`, containers, exceptions |
| [polynomial](polynomial/README.md) | a class with a property, operators, calls, indexing, iteration |
| [rolling](rolling/README.md) | NumPy arrays through the buffer protocol: read, change in place, return |
| [primes](primes/README.md) | releasing the GIL, Ctrl-C, native threads |
| [isprime](isprime/README.md) | a pure core that is proved correct, behind a thin layer |
| [ufuncs](ufuncs/README.md) | real NumPy ufuncs, with a C shim and `unsafe`: below the macros |

Build and test all of them, from the root of the repository:

```sh
python3 tools/pyext.py test examples                     # rustc
python3 tools/pyext.py test examples --backend rattle    # the Rattle compiler ($RATTLE, $RATTLE_STD)
```

Build one and run its demo (`build/py/rattle` for the Rattle backend):

```sh
python3 tools/pyext.py build hello
PYTHONPATH=build/py/shadow python3 examples/hello/demo.py
```

The demos of `rolling` and `ufuncs` need NumPy. Each example's test run also checks
that the demo prints what its README shows.
