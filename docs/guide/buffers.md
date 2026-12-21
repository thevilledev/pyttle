# Buffers and NumPy

Arrays cross the boundary without copies, through Python's buffer protocol. That covers NumPy arrays and
everything else that exports a buffer (`array.array`, `memoryview`, `bytearray`, ..). NumPy's C API is not used, so an
extension does not depend on NumPy. The Rattle blocks on this page are one module, `buffers` (see the
[note on the first guide page](functions.md)).

## Reading and writing arrays

<!-- module: buffers -->
```rust
use pyttle::{
    Dtype, Exc, NativeArray, ObjectSlot, PyBuffer, PyBufferMut, PyErr, PyModule, PyObject, PyResult, Python, RawBuffer,
    pyfunctions, pymodule,
};

pyfunctions! {
    mod buffer_fns;

    /// The dot product of two float64 arrays.
    fn dot(a: PyBuffer<f64>, b: PyBuffer<f64>) -> PyResult<f64> {
        if a.len() != b.len() {
            return Err(PyErr::value_error("lengths differ"));
        }
        Ok(a.as_slice().iter().zip(b.as_slice()).map(|(x, y)| x * y).sum())
    }

    /// out[i] = factor * values[i]
    fn scale_into(values: PyBuffer<f64>, factor: f64, out: PyBufferMut<f64>) -> PyResult<()> {
        let mut out = out;
        if out.overlaps(&values) {
            return Err(PyErr::value_error("output overlaps the input"));
        }
        if values.len() != out.as_slice().len() {
            return Err(PyErr::value_error("lengths differ"));
        }
        for (slot, value) in out.as_mut_slice().iter_mut().zip(values.as_slice()) {
            *slot = value * factor;
        }
        Ok(())
    }
}
```

- `PyBuffer<T>` borrows a buffer that is C-contiguous, in native byte order and aligned, with items of type `T`:
  `f64`, `f32`, `i8` to `i64`, `u8` to `u64`, `Bool8` (NumPy's `bool`), or `ObjectSlot` (`dtype=object`).
  `as_slice()` gives `&[T]`, `shape()` the extents.
- `PyBufferMut<T>` is the same for a writable buffer, with `as_mut_slice()`.
- Anything else is refused with an exception: another dtype is a `TypeError`, a strided or read-only array is refused by
  its exporter. On the Python side, `np.ascontiguousarray(x, dtype=float)` makes an array that fits.
- The buffer is released when the value is dropped, normally when the function returns.
- Two arguments may be the same memory. `overlaps()` tells; check it before you write to one while reading the
  other.

<!-- session: buffers -->
```pycon
>>> import buffers, array
>>> a = array.array("d", [1, 2, 3])
>>> buffers.dot(a, a)
14.0
>>> out = array.array("d", [0, 0, 0])
>>> buffers.scale_into(a, 10, out)
>>> out.tolist()
[10.0, 20.0, 30.0]
>>> buffers.scale_into(a, 10, a)
Traceback (most recent call last):
  ...
ValueError: output overlaps the input
>>> buffers.dot(a, array.array("i", [1, 2, 3]))
Traceback (most recent call last):
  ...
TypeError: argument 'b': buffer has format "i" and item size 4, expected float64
```

NumPy's own arrays behave the same:

<!-- session: buffers -->
```pycon
>>> import numpy as np
>>> x = np.arange(6.0)
>>> buffers.dot(x, x) == x @ x
np.True_
>>> buffers.dot(x[::2], x[::2])
Traceback (most recent call last):
  ...
ValueError: ndarray is not C-contiguous
```

## Returning arrays

`NativeArray::from_vec(py, vec, &shape)` gives a `Vec<T>` to Python without copying. The object exports the
buffer protocol; `np.asarray` of it is a writable view that keeps the vector alive.

<!-- module: buffers -->
```rust
pyfunctions! {
    mod array_fns;

    /// The multiplication table of 1 to `size`.
    fn table(py: Python, size: usize) -> PyResult<PyObject> {
        let count = size.checked_mul(size).ok_or_else(|| PyErr::new(Exc::OverflowError, "the table is too large"))?;
        let mut items: Vec<i64> = Vec::new();
        items.try_reserve_exact(count)?; // MemoryError instead of an abort
        for row in 1..=size as i64 {
            items.extend((1..=size as i64).map(|column| row * column));
        }
        NativeArray::from_vec(py, items, &[size, size])
    }
}
```

<!-- session: buffers -->
```pycon
>>> np.asarray(buffers.table(3))
array([[1, 2, 3],
       [2, 4, 6],
       [3, 6, 9]])
>>> memoryview(buffers.table(2)).tolist()
[[1, 2], [2, 4]]
```

The shape is in C order, and its product must be the number of items (`ValueError`).

## A dtype chosen at run time

`RawBuffer` takes any buffer. `dtype()` says what is in it, and `slice::<T>()` gives the items if `T` matches.
`format()`, `itemsize()`, `shape()` and `strides()` describe it; `RawBuffer::get_with_flags` asks for a strided
view, which is read through `as_ptr()` and `strides()` with `unsafe` code.

<!-- module: buffers -->
```rust
pyfunctions! {
    mod raw_fns;

    /// The sum of a float64 or int64 array.
    fn sum(values: &PyObject) -> PyResult<f64> {
        let raw = RawBuffer::get(values, false)?;
        match raw.dtype() {
            Dtype::F64 => Ok(raw.slice::<f64>().unwrap_or(&[]).iter().sum()),
            Dtype::I64 => Ok(raw.slice::<i64>().unwrap_or(&[]).iter().map(|item| *item as f64).sum()),
            other => Err(PyErr::type_error(format!("cannot sum {}", other.numpy_name()))),
        }
    }

    /// The type names of the items of an object array.
    fn kinds(items: PyBuffer<ObjectSlot>) -> Vec<String> {
        items.as_slice().iter().filter_map(|slot| slot.to_object()).map(|item| item.type_name()).collect()
    }
}

fn buffers_init(_py: Python, module: &PyModule) -> PyResult<()> {
    buffer_fns::register(module)?;
    array_fns::register(module)?;
    raw_fns::register(module)
}

pymodule!(PyInit_buffers, "buffers", "The code of the buffers page.", buffers_init);
```

<!-- session: buffers -->
```pycon
>>> buffers.sum(np.arange(4)), buffers.sum(np.arange(4.0))
(6.0, 6.0)
>>> buffers.sum(np.zeros(2, dtype="float32"))
Traceback (most recent call last):
  ...
TypeError: cannot sum float32
>>> buffers.kinds(np.array([1, "two", None], dtype=object))
['int', 'str', 'NoneType']
```

An `ObjectSlot` holds a pointer that belongs to the array. Turn it into an owned object with `to_object()` before
any Python code can run, since that code may replace the item. `replace(value)` stores one.

## Long computations

Take the slices first, then release the GIL around the arithmetic: see [The GIL and threads](threads.md).

## NumPy ufuncs

[`examples/ufuncs`](../../examples/ufuncs/README.md) registers real ufuncs with native inner loops. It is the one
place that uses NumPy's C API, through a C file of 70 lines.
