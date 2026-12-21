# polynomial: a class

What to look at in [`src/lib.rt`](src/lib.rt):

- `pub struct Poly` is an ordinary Rattle type; `pyclass!` puts it inside a Python object.
- `#[new]`, `#[staticmethod]` and `#[getter]` mark the constructor, `Poly.from_roots` and the property `degree`.
- `Operand` is a parameter type of the crate's own. It lets `+` and `*` take a polynomial or a number, and any other
  operand gives Python's usual `TypeError`.
- `__call__`, `__len__`, `__getitem__` and `__iter__` make `p(3)`, `len(p)`, `p[2]` and `for c in p` work.
- `__richcmp__` handles all six comparisons; here only `==` and `!=` have an answer.
- The flag `subclass` lets Python code derive from the class.

```sh
python3 tools/pyext.py build polynomial
PYTHONPATH=build/py/shadow python3 examples/polynomial/demo.py
```

[`demo.py`](demo.py) prints:

<!-- output -->
```text
Poly(1.0, 0.0, 2.0) has degree 2
p(3) = 19.0
p + 1 = Poly(2.0, 0.0, 2.0)
3 * p = Poly(3.0, 0.0, 6.0)
p * p = Poly(1.0, 0.0, 4.0, 0.0, 4.0)
p' = Poly(0.0, 4.0)
coefficients: [1.0, 0.0, 2.0] of x**2: 2.0
roots 1 and 2: Poly(2.0, -3.0, 1.0)
True False
p(x) = 1 x**0 + 2 x**2
TypeError: unsupported operand type(s) for +: 'polynomial.Poly' and 'str'
```

More: [Classes](../../docs/guide/classes.md).
