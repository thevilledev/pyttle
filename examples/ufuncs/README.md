# ufuncs: NumPy ufuncs with native loops

Functions of type `numpy.ufunc`, made from Rattle loops. Unlike the other examples this one works below pyttle's
macros, with `unsafe` code and a C file of its own. Read it when you need more than a function on arrays.

What to look at:

- [`csrc/npshim.c`](csrc/npshim.c) finds NumPy's ufunc constructor through the `_UFUNC_API` capsule. It needs no NumPy
  headers, so nothing has to be compiled against a NumPy version. The crate's `csrc` key in `rattle.toml` links it
  beside pyttle's own shim.
- [`csrc/abi.txt`](csrc/abi.txt) lists the C-API functions that file imports. The tools check them against Python's
  limited API.
- [`src/lib.rt`](src/lib.rt): `smoothstep_loop` and `lerp_loop` are `extern "C"` functions that NumPy calls, without the
  GIL, with pointers and byte strides. Each `unsafe` block says why it is sound.

```sh
python3 tools/pyext.py build ufuncs
PYTHONPATH=build/py/shadow python3 examples/ufuncs/demo.py
```

[`demo.py`](demo.py) prints:

<!-- output -->
```text
<class 'numpy.ufunc'> 3 ['ddd->d']
[0.  0.  0.5 1.  1. ]
0.15625
[[ 0. 10. 20.]
 [10. 15. 20.]]
[1.5 0.  1.5]
```

Broadcasting, casting, `out=` and `where=` come from NumPy; the loops know nothing about them.

More: [Architecture](../../docs/architecture.md), and [Buffers and NumPy](../../docs/guide/buffers.md) for the
simpler way.
