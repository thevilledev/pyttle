# pyttle

Write native Python extension modules in [Rattle](https://github.com/anthropics/rattle).
pyttle provides bindings for CPython, a command-line tool, and a Python build backend.
It supports functions, classes, exceptions, and zero-copy access to NumPy buffers.

**Experimental.** A panic can terminate the Python process. Rattle's verification
guarantees do not cover the extension module.

## Build your first module

Use x86-64 Linux with glibc, CPython 3.11–3.15 with development headers, a C compiler
(`cc`), binutils, and Rust 1.97 or later with Cargo. The generated project uses
Rattle's Rust dialect, so you can build it with Rust by default.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install pyttle
pyttle new fastmath
cd fastmath
pyttle develop
python -c 'import fastmath; print(fastmath.greet("Rattle"))'
pyttle build
```

Edit `src/lib.rt` and run `pyttle develop` again to try your changes.
`pyttle build` puts a wheel and a source distribution in `dist/`.
Users can install a compatible wheel with pip without a compiler.

## Using Rattle

The Rattle compiler and its compiled standard library are separate prerequisites.
With `RATTLE` set to the compiler and `RATTLE_STD` to the collected library,
run `pyttle build --backend rattle`. Rattle builds require x86-64-v3 (AVX2)
and exclude CPython 3.14.0. Free-threaded Python requires 3.15 and a separate
`abi3t` build.

## License

Apache-2.0. Copyright 2026 thevilledev. See the bundled LICENSE and NOTICE
for terms and information about distributing compiled extensions.
