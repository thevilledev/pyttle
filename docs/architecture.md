# Architecture

How a Rattle function becomes something Python can call. You do not need this page to use pyttle; it is for reading
or changing it.

## The layers

```text
your crate          pyfunctions! { .. }   pyclass! { .. }   pymodule!(..)
                         | macros write extern "C" entry points and registration code
crates/pyttle       args (binder)   conv   class   buffer   err   callback   module
                    Python (the token)   PyObject, PyDict, .. (references)
                         |
crates/pyttle_ffi   api.rt: 134 imported C functions    consts.rt    struct layouts
                         |                                   |
                    libpython (limited API)          csrc/pyshim.c: 18 C functions
```

**`crates/pyttle_ffi`** is the raw layer. Only raw pointers, integers, floats and `extern "C" fn` pointers cross it.
It also holds pure code over the C structs, such as deciding the dtype of a buffer.

**`crates/pyttle`** is the framework. `ffi` re-exports the raw layer, so your crate depends on `pyttle` alone.

**`crates/pydemo`** is the test extension. Every feature has a function or class in it, and tests in `tests/py/pydemo`.

## One call, step by step

For `greet("you")`, CPython calls the entry point that `pyfunctions!` wrote (its convention is
`METH_FASTCALL | METH_KEYWORDS`). The entry point

1. makes the token `py`, since CPython calls a builtin on a thread that is attached (holds the GIL, where there is one);
2. counts itself in the per-thread nesting counter (`callback::enter`), and raises `RecursionError` past the limit;
3. binds the arguments to one slot per parameter (`args`), without allocating when the call fits;
4. converts each slot with `FromPyObject::extract`, or evaluates the default;
5. calls your function;
6. converts the result with `PyReturn` and hands the reference to CPython. An `Err` is raised, and NULL returned.

Methods do the same after borrowing the value of `self`.

## The macros

They are `macro_rules!` macros that read one function or method at a time, because Rattle has no procedural macros.
Two consequences are visible in their use: identifiers cannot be pasted together, so you name the glue module and the
init symbol yourself; and each step re-emits what was gathered before it, so an invocation has a size limit
(40 items, 32 KiB), and crate roots raise rustc's `recursion_limit`.

Your functions are emitted unchanged. The entry point of `f` is another `f` inside the glue module.

## The C shim

`crates/pyttle/csrc/pyshim.c` has what Rattle cannot do, or should not:

- **Data symbols.** `Py_None`, `PyExc_ValueError` and `PyLong_Type` are variables of the interpreter, and Rattle cannot
  import variables. The shim returns their addresses.
- **Macros and layouts** that only the headers know, such as `PyModuleDef`. Static assertions compare the layouts that
  the Rattle side mirrors.
- **C-callable function addresses.** A function pointer taken in Rattle is not what C can call. Passing it through a
  foreign function converts it, so the shim has an identity function that is imported once per signature.
- **GC slots** (`tp_traverse`), which call a function pointer that CPython passes in.
- **Releasing the GIL at shutdown.** Before Python 3.14, a thread that asks for the GIL while the interpreter exits is
  ended with `pthread_exit`, which must not unwind through Rattle code. The shim parks such a thread.
- **The stack, for Python 3.14 and later.** See [below](#the-stack-and-python-314).
- **The check of the interpreter**, which must not read an object before it knows how objects are laid out.

## The list of C functions

`crates/pyttle/api/api.txt` lists every imported function with its C and its Rattle signature.
`crates/pyttle/api/api_abi3t.txt` has the six more that the flavor `abi3t` uses.
`tools/pyapi_gen.py rt` generates `crates/pyttle_ffi/src/api.rt` from it. `tools/pyapi_gen.py check`, which every build
runs, compiles the C signatures against the headers of the limited API, compares them with the Rattle ones, and checks
the constants. After a build, `tools/pyext.py abi` audits the symbols of the finished file.

To use another function of the limited API, add a line to `api.txt` and run `python3 tools/pyapi_gen.py rt`. An
extension with C code of its own lists that code's imports in an `abi.txt` beside it, as `examples/ufuncs/csrc` does.

## One file for several Pythons

Everything stays inside the limited API of CPython 3.11 (`Py_LIMITED_API 0x030B0000`), so one `.abi3.so` runs on 3.11
to 3.15. 3.11 is the oldest version whose limited API has the buffer protocol.

The init function checks the interpreter before anything else. It refuses versions before 3.11 and free-threaded
builds, which have [a flavor of their own](#the-flavor-for-free-threaded-python). The Rattle build also refuses

- 3.14.0, for the reason below;
- 3.16 and later, since it depends on how CPython checks the stack; `PYTTLE_ALLOW_NEWER=1` overrides that. The rustc
  build does not refuse them, but they are untested too.

### The stack and Python 3.14

Up to 3.13, CPython counts nested C calls. From 3.14 on it compares the stack pointer with limits that it keeps for each
thread. Close to them it raises `RecursionError`; below them it also puts off the deallocation of containers, which it
does to free long chains without recursion. A Rattle build runs on a stack of its own, and so does the C code that it
calls. There the limits of the thread's stack mean nothing: a deep recursion would overflow the module's stack, and
containers would not be freed until much later.

So each entry point tells CPython about the stack it is on (`PyUnstable_ThreadState_SetStackProtection`) and undoes
that when it returns. `stack::known()` does both; `callback::enter()`, with which every generated entry point begins,
contains it. It costs about 20 ns per call from Python. A nested call finds its stack known and does nothing. Several
pyttle modules can call each other through Python: they share the record of what CPython knows, one per thread.

CPython has these functions since 3.14.1. They are not in the limited API, so the shim imports them weakly, and nothing
changes for 3.11 to 3.13. 3.14.0 would end the process with a report of a stack overflow, so the Rattle build refuses
it.

## The flavor for free-threaded Python

CPython 3.15 has a second stable ABI, `abi3t`, for free-threaded and regular builds alike. With `--abi abi3t`, pyttle is
built for that one. What differs is in two places: `crates/pyttle_ffi/src/flavor.rs` and `crates/pyttle/src/flavor.rs` choose
between a file for `abi3` and one for `abi3t` that have the same names in them, and `#ifdef Py_TARGET_ABI3T` marks it in the C
shim. The rest is one source for both, and the constant `ffi::FREE_THREADED` tells it which it is.

**Objects are opaque.** Their header has another size on each build, so nothing reads it.

| | `abi3` | `abi3t` |
|---|---|---|
| The type of an object | read from the header | `Py_TYPE`, a function |
| The value of an instance | at a fixed offset | `PyObject_GetTypeData`: CPython puts a class's data behind that of its base |
| The module | `PyInit_NAME`, single-phase, a `PyModuleDef` | `PyModExport_NAME` returns slots (PEP 793): name, ABI, the exec function, whether the GIL is needed |
| The init function | runs once per process, as CPython arranges it | the same, as pyttle arranges it |

`PyInit_NAME` exists in `abi3t` files too. Only versions before 3.15 call it, and it raises an `ImportError`.

**Threads run at the same time.** Whatever relied on the GIL is done in another way:

| What | `abi3` | `abi3t` |
|---|---|---|
| The borrow flag of mutable classes | plain loads and stores | compare-and-exchange; acquire when taken, release when given back |
| Frozen classes | count shared borrows, for nobody | leave the flag alone, so that threads do not wait for each other's caches |
| The value of a class | any type | `Send + Sync`: the trait `ThreadSafe`, a supertrait of `PyClass` |
| The value's pointer | plain | atomic: `gc.get_objects()` finds an instance before its value is set |
| `ObjCell`, `ExcCell` | a pointer | a pointer and a lock, held while the object is increfed or replaced |
| A class or cell needed first by several threads | cannot happen | each may make one; the first one stored is everybody's |
| Items of lists and dicts | borrowed, then increfed | `PyList_GetItemRef`, `PyDict_GetItemRef` |
| Walking a dict, copying a bytearray | nobody interrupts | in a critical section of the object |
| `PyByteArray::as_mut_bytes` | there | missing: a resize on another thread would free the slice. `write` and `to_vec` copy |
| Items of object arrays | `ObjectSlot` | refused: nothing keeps another thread from releasing one |
| The reference count, in checked mode | looked at | not looked at |

Locks are held for a few instructions, and never while Python code runs: a thread that waits for one stays attached, and the
garbage collector waits for attached threads.

**The default is safe.** A module says "no GIL needed" unless its author says otherwise. The compiler checks what that takes
in safe code; for a crate with `unsafe` code or C files, `tools/pyext.py` insists on the author's word.

What it costs is in the [table of measurements](#what-the-flavors-cost).

### What the flavors cost

Nanoseconds per call on Python 3.15.3, release builds, the best of many runs on a shared machine, rustc / Rattle:

| | `abi3` | `abi3t` on the regular build | `abi3t` on 3.15t |
|---|---|---|---|
| `add(1, 2)` | 80 / 110 | 74 / 104 | 87 / 109 |
| `Point(1.0, 2.0)`, made and dropped | 168 / 222 | 174 / 239 | 178 / 242 |
| `point.distance(q)`, a frozen class | 69 / 79 | 72 / 105 | 80 / 99 |
| `counter.peek()`, a shared borrow | 45 / 60 | 58 / 73 | 61 / 68 |

One call after the other is a little slower without a GIL. What it buys is that threads run at once:
`primes.count_holding`, which never releases the GIL, takes 0.38 s / 0.20 s on one thread of 3.15t and 0.10 s / 0.05 s on
four.

## Classes

Every instance has the same 48 bytes: the object header, a pointer to the boxed Rattle value, a borrow flag, the
weak-reference list and the instance dict. A type check and one load reach the value. (In the `abi3t` flavor it is the last
four, 32 bytes, behind a header of CPython's choice.)

`pyclass!` fills a `ClassSpec`; `class::create_type` turns it into a heap type with `PyType_FromSpecWithBases`, when
the class is first used. `__repr__`, `__str__`, `__hash__` and `__richcmp__` get native slots. The other special
methods are registered as ordinary methods and then assigned to the finished type once more, which makes CPython fill
the slots with its own wrappers, as for a class written in Python.

## Two builds of one source

The crates are written in Rattle's Rust dialect (`#![dialect(Rust)]`), limited to what rustc accepts as well.
`tools/shadow.py` copies each `.rt` file to a `.rs` file line by line, with three markers for the few differences:

| In the source | rustc build |
|---|---|
| `#![dialect(Rust)]` | removed |
| `code // @rattle`, or lines between `// @rattle-begin` and `// @rattle-end` | removed |
| `// @shadow: code` | becomes `code` |

pyttle uses them for the allocator and for one constant. Line numbers stay the same.

The Rattle build (`tools/rattle-build`) runs the compiler's steps for each crate in dependency order: `interface`,
`bodies`, `object`. With `--release`, one `object -O3 --whole-program` replaces the objects of the single crates. An
extension then needs three more steps, in `tools/pyext.py`:

1. `rattle imports` lists the foreign functions that the objects call;
2. `cc -shared` links that list and the C files into an *image*, a shared object with everything but the Rattle code;
3. `rattle link --unproved --image` adds the Rattle code and writes the `.abi3.so`.

The macros need more than the compiler's default limits for macro expansion, so `tools/rattle-build` passes higher ones.

### Where they differ

| Topic | Rattle build | rustc build |
|---|---|---|
| A panic | SIGILL, status 132 | SIGABRT, status 134 |
| The stack | the module's own, 16 MiB with 4 MiB of it for C code; overflow is SIGTRAP, status 133 | the thread's C stack; overflow is SIGSEGV |
| Calls from Python | 10 to 15 ns more per call, for the switch of stacks; 20 ns more again on Python 3.14 and later | |
| `sin`, `exp`, `powf`, .. | Rattle's own functions; the last bit may differ from the C library's | the C library's |
| Python 3.14.0; 3.16 and later | refused at import | not refused; 3.16 is untested |
| `size_of_val(slice)` | not accepted; write `len * size_of::<T>()` | |
| `Box<str>` (`into_boxed_str`) | does not exist; use `String::leak` | |
| overriding `Iterator::fold`, `Clone::clone_from`, `PartialEq::ne`, .. | not accepted: they are `final` in Rattle's library | |

`tools/lint_rt.py` reports most constructs that only one of the two accepts, so that the quick build does not mislead
you. Apart from the table, no difference in results was found: the same tests pass on both.

In release builds, code that computes runs about as fast on both. In measurements on a shared machine,
`pydemo.add(1, 2)` took about 75 ns on the Rattle build and 61 ns on the rustc build. Development builds of Rattle are
up to twice as slow as optimized ones.

## What is not proved

Rattle can prove a program correct against its contracts, down to the machine code. The framework uses none of that. Its
crates contain no contracts, and the link step says `--unproved`. The compiler then checks types, borrows and `Send`,
as rustc does, and the Rust dialect checks indexing and integer arithmetic at run time (a failed check is a panic).
Beyond that Rattle makes no guarantees for unproved builds; its documentation warns that even safe code can corrupt
memory in them.

What takes the place of proofs:

- each `unsafe` block states why it is sound (`tools/lint_rt.py` insists on the comment);
- layouts, constants and signatures are compared with Python's headers when a module is built;
- the pydemo suite covers every feature, including hostile arguments, reference counts, threads and interpreter
  shutdown, on both backends;
- [checked mode](guide/memory.md#checked-mode) verifies results, the GIL and reference counts at run time;
- for free-threaded Python, `tests/py/pydemo/test_free_threading.py` lets many threads loose on the same objects. The borrow
  flag, the owned references, the critical sections, the cells' locks and the exchange of class objects were each taken out
  once, to see that these tests notice.

A crate of yours that does not depend on pyttle can be proved, and called from a module: see
[Verified cores](verified.md).
