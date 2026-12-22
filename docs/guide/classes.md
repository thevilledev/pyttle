# Classes

`pyclass!` puts a Rattle value inside a Python object and gives it methods. The Rattle blocks on this page are
one module, `classes` (see the [note on the first guide page](functions.md)).

## A class

<!-- module: classes -->
```rust
use pyttle::{
    CompareOp, Exc, PyErr, PyModule, PyObject, PyRef, PyRefMut, PyResult, Python, class, pyclass, pyfunctions, pymethods,
    pymodule,
};

pub struct Money {
    cents: i64,
}

pyclass! {
    mod money_glue;
    /// An amount of money.
    class Money("classes.Money", subclass) extends [money_more] {
        #[new]
        fn new(cents: i64 = 0) -> PyResult<Money> {
            if cents < 0 {
                return Err(PyErr::new(Exc::ValueError, "cents must not be negative"));
            }
            Ok(Money { cents })
        }

        /// The whole units.
        #[getter]
        fn units(&self) -> i64 {
            self.cents / 100
        }

        #[staticmethod]
        fn zero() -> Money {
            Money { cents: 0 }
        }

        /// Reads "12.34". Called on a subclass, it makes an instance of that subclass.
        #[classmethod]
        fn parse(cls: &PyObject, py: Python, text: &str) -> PyResult<PyObject> {
            let (units, cents) = text.split_once('.').unwrap_or((text, "0"));
            let value = units.parse::<i64>()?.wrapping_mul(100).wrapping_add(cents.parse::<i64>()?);
            class::new_instance_of(py, cls, Money { cents: value })
        }

        fn __repr__(&self) -> String {
            format!("Money({})", self.cents)
        }

        fn __hash__(&self) -> PyResult<isize> {
            Ok(self.cents as isize)
        }

        fn __richcmp__(&self, other: &Money, op: CompareOp) -> bool {
            op.matches(self.cents.cmp(&other.cents))
        }

        fn __add__(&self, other: &Money) -> Money {
            Money { cents: self.cents.saturating_add(other.cents) }
        }
    }
}
```

<!-- session: classes -->
```pycon
>>> from classes import Money
>>> price = Money(1250)
>>> price, price.units, Money.zero()
(Money(1250), 12, Money(0))
>>> price + Money.parse("0.50") == Money(1300)
True
>>> sorted([Money(3), Money(1), Money(2)])
[Money(1), Money(2), Money(3)]
>>> price == "12.50", {price: "coffee"}[Money(1250)]
(False, 'coffee')
>>> price + 1
Traceback (most recent call last):
  ...
TypeError: unsupported operand type(s) for +: 'classes.Money' and 'int'
```

- `mod money_glue;` names the module that holds the generated code.
- `"classes.Money"` is the module and name that Python shows. The flags after it are described
  [below](#class-flags).
- The methods are written into an ordinary `impl Money`, so Rattle code can call them.
- The markers are `#[new]`, `#[getter]`, `#[setter]`, `#[staticmethod]` and `#[classmethod]`. A classmethod
  receives the class it was called through as its first parameter. Any other method takes `&self` or `&mut self`.
- Arguments work as in [functions](functions.md#arguments).
- Without `#[new]`, Python cannot create instances (`TypeError`). Native code still can: returning a value of the
  type makes one, and `class::new_instance_of(py, &subclass, value)` makes one of a subclass.

The grammar:

```text
pyclass! { mod GLUE; DOC* class TYPE ( "module.Name" [, FLAG]* ) [extends [GLUE2, ..]] { METHOD* } }
pymethods! { mod GLUE2; for TYPE { METHOD* } }
FLAG   := subclass | weakref | dict | mutable
MARKER := #[new] | #[getter] | #[setter] | #[staticmethod] | #[classmethod]
```

## Class flags

| Flag | Effect |
|---|---|
| `subclass` | Python code may subclass it. Subclasses inherit `#[new]` and get instances of themselves. |
| `mutable` | Methods may take `&mut self`; see [below](#mutable-classes). |
| `weakref` | Instances can be weakly referenced. |
| `dict` | Instances have a `__dict__` for free attributes, and take part in [garbage collection](memory.md#reference-cycles). |

## Special methods

`__repr__`, `__str__`, `__hash__` and `__richcmp__` fill native slots of the type. Every other special method
(`__len__`, `__getitem__`, `__contains__`, `__iter__`, `__call__`, `__add__`, `__radd__`, `__bool__`, ..) is an
ordinary method that CPython wires to its slot, as for a class written in Python. That costs one attribute lookup
more per call.

- **Comparison** is one method, `__richcmp__(&self, other: T, op: CompareOp)`. An `other` that does not convert
  answers `NotImplemented`, so `price == "12.50"` is `False`, and so is `x == 10**30` for an `i64` operand. A
  `RuntimeError` (a mutably borrowed operand), `RecursionError`, `MemoryError`, `SystemError` or
  `KeyboardInterrupt` is raised. A class with `__richcmp__` and no `__hash__` is unhashable, as in Python.
- **Binary operators** answer `NotImplemented` for an operand of the wrong type, so Python tries the other
  operand's reflected method and then raises its usual `TypeError`.
- **Iteration**: `__iter__` can return a `PyIterator` over a list, or an instance of a class with `__next__`
  that returns `Err(PyErr::new(Exc::StopIteration, ""))` at the end. A method cannot return its own receiver, so
  an iterator's own `__iter__` has to return a new object.
- `__del__`, `__new__`, `__init__`, `__getattribute__`, `__setattr__` and `__delattr__` are refused when the type
  is created. Use `Drop` for `__del__` and `#[new]` for the constructors.

`__hash__` returns a `Result` of an `isize`. `__repr__`, `__str__`, `__hash__`, `__richcmp__` and getters may
take `py: Python` as their last parameter.

## Mutable classes

A class is **frozen** by default: methods take `&self`, and state that changes sits in an atomic or a `Mutex`. (A `Cell` or
`RefCell` does it too, but only in modules for Python with a GIL: see
[Free-threaded Python](threads.md#what-the-compiler-checks).)

A class with the flag `mutable` also allows `&mut self`. Python code can call back into an object while one of
its methods runs, so each instance carries a borrow flag; a call that would alias a mutable borrow raises
`RuntimeError` instead. On free-threaded Python the call may come from another thread, with the same result.

<!-- module: classes -->
```rust
pub struct Counter {
    value: i64,
    step: i64,
}

pyclass! {
    mod counter_glue;
    /// A counter that is changed in place.
    class Counter("classes.Counter", mutable) {
        #[new]
        fn new(step: i64 = 1) -> PyResult<Counter> {
            Ok(Counter { value: 0, step })
        }

        /// What one tick adds.
        #[getter]
        fn step(&self) -> i64 {
            self.step
        }

        #[setter]
        fn set_step(&mut self, step: i64) -> PyResult<()> {
            if step == 0 {
                return Err(PyErr::value_error("step must not be zero"));
            }
            self.step = step;
            Ok(())
        }

        fn tick(&mut self) -> i64 {
            self.value = self.value.wrapping_add(self.step);
            self.value
        }

        /// Calls `function()` while this counter is mutably borrowed.
        fn tick_with(&mut self, function: &PyObject) -> PyResult<PyObject> {
            self.tick();
            function.call0()
        }
    }
}

pyfunctions! {
    mod counter_fns;

    fn larger(a: PyRef<Counter>, b: PyRef<Counter>) -> i64 {
        a.value.max(b.value)
    }

    fn reset(counter: PyRefMut<Counter>) {
        let mut counter = counter;
        counter.value = 0;
    }
}
```

<!-- session: classes -->
```pycon
>>> import classes
>>> counter = classes.Counter()
>>> counter.step = 5
>>> counter.tick(), counter.tick()
(5, 10)
>>> counter.step = 0
Traceback (most recent call last):
  ...
ValueError: step must not be zero
>>> counter.tick_with(counter.tick)
Traceback (most recent call last):
  ...
RuntimeError: already borrowed
>>> classes.larger(counter, counter)
15
>>> classes.reset(counter)
>>> counter.tick()
5
```

As arguments, instances of a frozen class are taken as `&T`, and those of a mutable class as `PyRef<T>` or
`PyRefMut<T>`.

**Setters** return `PyResult<()>`, or a `Result` with your own error type. A setter `set_x` belongs to property
`x`: the prefix is dropped, and a getter and a setter of one name are joined in either order. It takes
`&mut self`, or `&self` in a frozen class with interior mutability. Deleting the property raises
`AttributeError`. A property may have a setter only; it keeps the setter's doc comment.

## More methods in another block

`pymethods!` adds methods from another invocation or file, which keeps each invocation under the limit of 40
items and 32 KiB. The class lists the glue modules in `extends [..]`, as `Money` does above.

<!-- module: classes -->
```rust
pymethods! {
    mod money_more;
    for Money {
        /// Splits into `parts` amounts that differ by at most one cent.
        fn split(&self, parts: i64) -> PyResult<Vec<Money>> {
            if parts < 1 {
                return Err(PyErr::value_error("parts must be positive"));
            }
            let (share, rest) = (self.cents / parts, self.cents % parts);
            Ok((0..parts).map(|part| Money { cents: share + i64::from(part < rest) }).collect())
        }
    }
}

fn classes_init(_py: Python, module: &PyModule) -> PyResult<()> {
    module.add_class::<Money>()?;
    module.add_class::<Counter>()?;
    counter_fns::register(module)
}

pymodule!(PyInit_classes, "classes", "The code of the classes page.", classes_init);
```

<!-- session: classes -->
```pycon
>>> Money(100).split(3)
[Money(34), Money(33), Money(33)]
>>> class Price(Money):
...     """A Python subclass."""
...     def label(self):
...         return f"{self.units} coins"
>>> Price.parse("7.00").label(), type(Price.parse("7.00")).__name__
('7 coins', 'Price')
```

## Below the macros

`pyclass!` fills a `ClassSpec`. A crate can fill one by hand and implement `PyClass` for its type; it then also
gets immutable types, extra members and slots, a base type that shares the layout, buffer slots, and
`class::payload_unchecked` for loops over many objects. `crates/pydemo/src/point.rt` and `NativeArray` in
`crates/pyttle/src/buffer/export.rt` are written this way.

One native class cannot inherit from another through the macros.
