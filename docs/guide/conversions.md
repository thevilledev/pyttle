# Conversions

Which Rattle type takes and gives which Python type, and how to work with Python objects directly. The Rattle
blocks on this page are one module, `conversions` (see the [note on the first guide page](functions.md)).

## The table

| Rattle type | From Python | To Python |
|---|---|---|
| `()` | | `None` |
| `bool` | exactly `True` or `False` (NumPy's `bool_` is refused) | `bool` |
| `i64 i32 u32 u64 isize usize` | anything with `__index__`, range-checked (`OverflowError`) | `int` |
| `f64` | `float`, `int`, anything with `__float__` | `float` |
| `&str`, `String` | `str` only | `str` |
| `&[u8]` | `bytes` | `bytes` |
| `Vec<u8>` | `bytes` or `bytearray` | `bytes` |
| `Option<T>` | `None` or `T` | `None` or `T` |
| `Vec<T>` | any sequence except `str`, `set`, `dict` | `list` |
| `(A, B)` to `(A, B, C, D)` | a sequence of that length | `tuple` |
| `BTreeMap<K, V>`, `HashMap<K, V>` | `dict` only (a snapshot; the last of equal keys wins) | `dict` in the map's order |
| `BTreeSet<T>`, `HashSet<T>` | `set` or `frozenset` only | `set` |
| `PyObject`, `&PyObject` | any object, owned or borrowed | itself |
| `PyTuple PyList PyDict PySet PySlice PyBytes PyByteArray PyType PyModule`, and `&` of each | that type, checked | itself |
| `PyIterator` | `iter(argument)`, any iterable | the iterator |
| `VarArgs`, `VarKwargs` | the rest of the call ([Functions](functions.md#arguments)) | |
| `&T` for a frozen class `T`; `PyRef<T>`, `PyRefMut<T>` for a mutable one | an instance of `T` or of a subclass | |
| `T` for a class `T` | | a new instance |
| `PyBuffer<T>`, `PyBufferMut<T>` | the buffer protocol ([Buffers](buffers.md)) | |
| `PyShared` | any object, to be kept in a class ([Memory](memory.md#ownership)) | itself |
| `Python` | the token `py`; takes no argument | |

`f32`, `char`, the 8- and 16-bit integers and the 128-bit ones have no conversion; use a wider type or a
buffer.

Items of a `Vec`, map or set must own their data: `Vec<String>` is accepted, `Vec<&str>` is not, because each
item is released before the vector is complete. An error inside a container says where it happened: `item 3: ..`,
`dict key: ..`, `dict value: ..`, `set item: ..`.

<!-- module: conversions -->
```rust
use pyttle::{FromPyObject, IntoPyObject, PyDict, PyErr, PyList, PyModule, PyObject, PyResult, PySlice, Python, pyfunctions, pymodule};
use std::collections::{BTreeMap, BTreeSet};

pyfunctions! {
    mod table_fns;

    fn lengths(words: Vec<String>) -> BTreeMap<String, usize> {
        words.into_iter().map(|word| (word.clone(), word.chars().count())).collect()
    }

    fn common(a: BTreeSet<i64>, b: BTreeSet<i64>) -> BTreeSet<i64> {
        a.intersection(&b).copied().collect()
    }

    fn middle(pair: (f64, f64)) -> Option<f64> {
        if pair.0 <= pair.1 { Some((pair.0 + pair.1) / 2.0) } else { None }
    }

    fn checksum(data: &[u8]) -> u32 {
        data.iter().fold(0, |sum, byte| sum.wrapping_mul(31).wrapping_add(u32::from(*byte)))
    }
}
```

<!-- session: conversions -->
```pycon
>>> import conversions
>>> conversions.lengths(["one", "three"])
{'one': 3, 'three': 5}
>>> conversions.common({1, 2, 3}, frozenset([2, 3, 4]))
{2, 3}
>>> conversions.middle([1, 2]), conversions.middle((2, 1))
(1.5, None)
>>> conversions.checksum(b"ab")
3105
>>> conversions.lengths(["one", 2])
Traceback (most recent call last):
  ...
TypeError: argument 'words': item 1: expected str, got int
```

## Working with objects

`PyObject` owns a reference; `&PyObject` borrows one. Cloning takes a new reference, dropping gives it back. Its
methods mirror Python's operations, and most can fail, because they may run Python code:

| Python | Rattle |
|---|---|
| `o.name`, `o.name = v` | `o.getattr(c"name")?`, `o.setattr(c"name", &v)?` |
| `o()`, `o(x)`, `o(*args, **kwargs)` | `o.call0()?`, `o.call1(x)?`, `o.call(&args, Some(&kwargs))?` |
| `o.method()`, `o.method(x)` | `o.call_method0(c"method")?`, `o.call_method1(c"method", x)?` |
| `o[k]`, `o[k] = v`, `len(o)` | `o.get_item(k)?`, `o.set_item(k, v)?`, `o.len()?` |
| `for x in o` | `for x in o.iter()? { let x = x?; .. }` |
| `o is None`, `isinstance(o, c)`, `a == b` | `o.is_none()`, `o.is_instance(&c)?`, `a.eq(&b)?` |
| `str(o)`, `repr(o)`, `hash(o)`, `bool(o)` | `o.str()?`, `o.repr()?`, `o.hash()?`, `o.is_true()?` |
| `import json` | `py.import(c"json")?` |
| convert | `o.extract::<T>()?`, `value.into_pyobject(py)?` |

`c"name"` is a C string literal. The typed wrappers (`PyDict`, `PyList`, ..) add constructors and the operations of
their type: `PySet`, for example, has `new`, `frozen`, `len`, `contains`, `add`, `discard` and `items`. `as_object()`
gives the plain object. `PyIterator` is a Rattle `Iterator` whose items are `PyResult<PyObject>`.
`PySlice::indices(len)` clips a slice the way CPython does and gives start, stop, step and count.

<!-- module: conversions -->
```rust
pyfunctions! {
    mod object_fns;

    /// `json.dumps(value, indent=1)`
    fn to_json(py: Python, value: &PyObject) -> PyResult<PyObject> {
        let options = PyDict::new(py)?;
        options.set("indent", 1i64)?;
        let arguments = pyttle::PyTuple::new(py, vec![value.clone()])?;
        py.import(c"json")?.getattr(c"dumps")?.call(&arguments, Some(&options))
    }

    /// The numbers 0 to 9 at `part`, which is an index or a slice.
    fn digits(py: Python, part: &PyObject) -> PyResult<PyObject> {
        if let Ok(slice) = part.extract::<&PySlice>() {
            let found = slice.indices(10)?;
            let items = (0..found.count as isize).map(|step| (found.start + step * found.step).into_pyobject(py));
            return Ok(PyList::new(py, items.collect::<PyResult<Vec<PyObject>>>()?)?.into_object());
        }
        part.extract::<i64>()?.rem_euclid(10).into_pyobject(py)
    }
}
```

<!-- session: conversions -->
```pycon
>>> print(conversions.to_json({"a": [1]}))
{
 "a": [
  1
 ]
}
>>> conversions.digits(12), conversions.digits(slice(1, None, 3)), conversions.digits(slice(None, None, -4))
(2, [1, 4, 7], [9, 5, 1])
```

## Your own types

Implement `FromPyObject` to take a type as a parameter, and `IntoPyObject` to return one. (`pyclass!` does this
for classes.) The macros `impl_py_return!` and `impl_list_item!` mark a returned type as usable without a
`Result`, and inside a `Vec`.

<!-- module: conversions -->
```rust
/// A colour, written `"#rrggbb"` in Python.
pub struct Colour(u32);

impl<'a> FromPyObject<'a> for Colour {
    fn extract(object: &'a PyObject) -> PyResult<Colour> {
        let digits = object.extract::<&str>()?.strip_prefix("#").filter(|digits| digits.len() == 6);
        let value = digits.and_then(|digits| u32::from_str_radix(digits, 16).ok());
        value.map(Colour).ok_or_else(|| PyErr::value_error("expected a colour like '#ff8000'"))
    }
}

impl IntoPyObject for Colour {
    fn into_pyobject(self, py: Python) -> PyResult<PyObject> {
        format!("#{:06x}", self.0).into_pyobject(py)
    }
}

pyttle::impl_py_return!(Colour);

pyfunctions! {
    mod colour_fns;

    fn invert(colour: Colour) -> Colour {
        Colour(0xffffff - colour.0)
    }
}

fn conversions_init(_py: Python, module: &PyModule) -> PyResult<()> {
    table_fns::register(module)?;
    object_fns::register(module)?;
    colour_fns::register(module)
}

pymodule!(PyInit_conversions, "conversions", "The code of the conversions page.", conversions_init);
```

<!-- session: conversions -->
```pycon
>>> conversions.invert("#ff8000")
'#007fff'
>>> conversions.invert("orange")
Traceback (most recent call last):
  ...
ValueError: expected a colour like '#ff8000'
```
