# rolling: NumPy arrays

Arrays go in and out through Python's buffer protocol. NumPy's C API is not involved, and `array.array` works as well.

What to look at in [`src/lib.rt`](src/lib.rt):

- `moving_average` borrows a float64 array as a slice (`PyBuffer<f64>`), computes without the GIL, and returns its
  `Vec` as an array without copying it (`NativeArray`).
- `rescale` changes the caller's array in place (`PyBufferMut<f64>`).
- `column_means` reads the shape of a two-dimensional array.
- `largest` picks the code for the dtype at run time (`RawBuffer`).

```sh
python3 tools/pyext.py build rolling
PYTHONPATH=build/py/shadow python3 examples/rolling/demo.py
```

[`demo.py`](demo.py) prints:

<!-- output -->
```text
NativeArray d (4,)
[1.5 4.  4.5 1.5]
[ 1.66666667  3.33333333 10.          5.          0.        ]
[2. 3.]
7.0 0.5
ValueError: window must be 1 to 5, got 9
TypeError: argument 'values': buffer has format "l" and item size 8, expected float64
ValueError: ndarray is not C-contiguous
TypeError: unsupported dtype bool
```

More: [Buffers and NumPy](../../docs/guide/buffers.md).
