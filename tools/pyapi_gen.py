#!/usr/bin/env python3
"""The C-API import lists of pyttle.

`crates/pyttle/api/api.txt` names every CPython function that pyttle imports, one per line:

    group | C return | name | C params | Rattle params | Rattle return | notes

`api_abi3t.txt` beside it has those that only the abi3t flavor imports as well.

    tools/pyapi_gen.py rt                          write crates/pyttle_ffi/src/api.rt and flavor/api_abi3t.rt from them
    tools/pyapi_gen.py check [--abi ABI] [FILE..]  verify the lists, the generated files and the constants
    tools/pyapi_gen.py names [FILE..]              print the function names (what `pyext.py abi` allows)

`check` proves, with the headers and the library of the Python that runs it:
  * every function exists in the limited API of 3.11 (`--abi abi3t`: in the stable ABI for free-threaded builds, 3.15)
    with exactly the C type written here (a C file that assigns each function to a pointer of that type, compiled with
    -Werror=incompatible-pointer-types);
  * the Rattle column spells that C type, parameter by parameter;
  * every name is an exported symbol of the running interpreter;
  * the generated files are what `rt` would write;
  * every constant of crates/pyttle_ffi/src/consts.rt has the value of the C macro of the same name.
FILE arguments are `abi.txt` lists of extensions with C files of their own (same format, checked the same
way); every `crates/*/csrc/abi.txt` and `examples/*/csrc/abi.txt` is included without being named.
"""

import ast
import ctypes
import os
import re
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_TXT = ROOT / "crates" / "pyttle" / "api" / "api.txt"
API_RT = ROOT / "crates" / "pyttle_ffi" / "src" / "api.rt"
ABI3T_TXT = API_TXT.with_name("api_abi3t.txt")
ABI3T_RT = API_RT.parent / "flavor" / "api_abi3t.rt"
CONSTS_RT = ROOT / "crates" / "pyttle_ffi" / "src" / "consts.rt"
LIMITED_API = "0x030B0000"
# What the C compiler gets for each flavor. The constants are those of the older API in both: pyttle hands CPython the
# slot numbers that every version knows.
SIGNATURES = {"abi3": [f"-DPy_LIMITED_API={LIMITED_API}"], "abi3t": ["-DPy_TARGET_ABI3T=0x030F0000"]}
CONSTANTS = {"abi3": SIGNATURES["abi3"], "abi3t": SIGNATURES["abi3"] + SIGNATURES["abi3t"]}

GROUPS = {
    "rc": "Reference counts",
    "err": "Errors and warnings",
    "num": "Numbers",
    "str": "Text and bytes",
    "seq": "Tuples, lists, dicts, sequences, iterators, slices",
    "obj": "Object protocol",
    "type": "Types",
    "mod": "Modules and imports",
    "buf": "Buffer protocol",
    "gil": "GIL and interpreter state",
    "cap": "Capsules",
}

# How each C type of the lists is spelled on the Rattle side (LP64). Pointers lose their spaces first.
RATTLE_TYPES = {
    "void": "",
    "int": "c_int",
    "long": "c_long",
    "unsigned long": "c_ulong",
    "long long": "i64",
    "unsigned long long": "u64",
    "double": "f64",
    "char": "c_char",
    "size_t": "usize",
    "Py_ssize_t": "isize",
    "Py_hash_t": "isize",
    "PyGILState_STATE": "c_int",
    "PyCapsule_Destructor": "*mut c_void",
    "void*": "*mut c_void",
    "char*": "*mut c_char",
    "const char*": "*const c_char",
    "char**": "*mut *mut c_char",
    "Py_ssize_t*": "*mut isize",
    "PyObject*": "*mut PyObject",
    "PyObject**": "*mut *mut PyObject",
    "PyTypeObject*": "*mut PyTypeObject",
    "PyType_Spec*": "*mut PyType_Spec",
    "PyMethodDef*": "*mut PyMethodDef",
    "PyModuleDef*": "*mut PyModuleDef",
    "PyThreadState*": "*mut PyThreadState",
    "Py_buffer*": "*mut Py_buffer",
    "const Py_buffer*": "*const Py_buffer",
    "PyCriticalSection*": "*mut PyCriticalSection",
}

# Types of the Rattle side that a declaration may name, and where api.rt finds them.
FFI_TYPES = ["PyCriticalSection", "PyMethodDef", "PyModuleDef", "PyObject", "PyThreadState", "PyTypeObject", "PyType_Spec", "Py_buffer"]
C_TYPES = ["c_char", "c_int", "c_long", "c_ulong", "c_void"]


class Entry:
    def __init__(self, path, number, fields):
        if len(fields) < 6:
            sys.exit(f"{path}:{number}: expected at least 6 fields separated by `|`, found {len(fields)}")
        self.group, self.c_return, self.name, self.c_params, self.rt_params, self.rt_return = fields[:6]
        self.notes = fields[6] if len(fields) > 6 else ""
        self.where = f"{path}:{number}"
        if self.group not in GROUPS:
            sys.exit(f"{self.where}: unknown group `{self.group}` (known: {', '.join(GROUPS)})")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", self.name):
            sys.exit(f"{self.where}: `{self.name}` is not a C identifier")
        if "..." in self.c_params:
            sys.exit(f"{self.where}: `{self.name}` is variadic, which Rattle cannot import")

    def rattle(self):
        result = f" -> {self.rt_return}" if self.rt_return else ""
        return f"    pub fn {self.name}({self.rt_params}){result};"


def read_list(path):
    entries = []
    for number, line in enumerate(Path(path).read_text().split("\n"), 1):
        if not line.strip() or line.startswith("#"):
            continue
        entries.append(Entry(path, number, [field.strip() for field in line.split("|")]))
    names = [entry.name for entry in entries]
    for name in sorted(set(names)):
        if names.count(name) > 1:
            sys.exit(f"{path}: `{name}` is listed {names.count(name)} times")
    return entries


def render_rt(entries, source="api.txt", what="CPython's stable ABI (3.11) that pyttle imports", root="super"):
    used = "\n".join(entry.rattle() for entry in entries)
    ffi_types = [name for name in FFI_TYPES if re.search(rf"\b{name}\b", used)]
    c_types = [name for name in C_TYPES if re.search(rf"\b{name}\b", used)]
    lines = ["#![dialect(Rust)]"] if root == "crate" else []  # below a .rs file, which hands no dialect down
    lines += [
        f"// GENERATED from api/{source} by tools/pyapi_gen.py rt. Do not edit: change {source} and run it again.",
        "//",
        f"// The {len(entries)} functions of {what}. Every one is a real",
        "// exported symbol: no macro, no variadic function, no data symbol.",
        "",
        f"use {root}::{{{', '.join(ffi_types)}}};",
        f"use std::ffi::{{{', '.join(c_types)}}};",
        "",
        'unsafe extern "C" {',
    ]
    group = None
    for entry in entries:
        if entry.group != group:
            group = entry.group
            lines.append(f"    // {GROUPS[group]}")
        lines.append(entry.rattle())
    lines.append("}")
    return "\n".join(lines) + "\n"


def c_type(text):
    return re.sub(r"\s*\*\s*", "*", text.strip())


def check_mapping(path, entries):
    """The Rattle column must be the C column, type by type: the C compiler never sees the Rattle one."""
    ok = True

    def expect(entry, what, c_text, rattle_text):
        nonlocal ok
        wanted = RATTLE_TYPES.get(c_type(c_text))
        if wanted is None:
            print(f"FAIL {entry.where}: {what} of `{entry.name}`: C type `{c_text.strip()}` is not in RATTLE_TYPES")
            ok = False
        elif wanted != rattle_text.strip():
            print(f"FAIL {entry.where}: {what} of `{entry.name}` is `{rattle_text.strip()}`, "
                  f"but `{c_text.strip()}` is `{wanted or '()'}`")
            ok = False

    for entry in entries:
        expect(entry, "the result", entry.c_return, entry.rt_return)
        c_params = [] if entry.c_params in ("", "void") else entry.c_params.split(",")
        rt_params = [param for param in entry.rt_params.split(",") if param.strip()]
        if len(c_params) != len(rt_params):
            print(f"FAIL {entry.where}: `{entry.name}` has {len(c_params)} C parameters and {len(rt_params)} Rattle ones")
            ok = False
            continue
        for number, (c_param, rt_param) in enumerate(zip(c_params, rt_params), 1):
            match = re.fullmatch(r"(.*?)(\w+)", c_param.strip())
            name, _, rt_type = rt_param.partition(":")
            if not match or not match.group(1).strip() or not rt_type:
                print(f"FAIL {entry.where}: parameter {number} of `{entry.name}` needs a name and a type on both sides")
                ok = False
                continue
            expect(entry, f"parameter {number}", match.group(1), rt_type)
    return ok


def include_dir():
    return sysconfig.get_paths()["include"]


def generated():
    """The generated files with what they should hold."""
    return {API_RT: render_rt(read_list(API_TXT)),
            ABI3T_RT: render_rt(read_list(ABI3T_TXT), ABI3T_TXT.name,
                                "the stable ABI for free-threaded builds (3.15) that only abi3t imports", "crate")}


def compile_check(source, what, defines):
    """Compiles `source` (syntax and types only) with these macros. Returns True when it is accepted."""
    # the package `pyttle` names a folder of the project that it builds: its own may be read-only
    scratch = Path(os.environ.get("PYTTLE_SCRATCH") or ROOT / "build" / "tmp") / "pyapi_gen"
    scratch.mkdir(parents=True, exist_ok=True)
    path = scratch / f"{what}.c"
    path.write_text(source)
    command = ["cc", "-fsyntax-only", "-Wall", "-Wextra", "-Wno-unused-variable", "-Werror=incompatible-pointer-types",
               *defines, "-I", include_dir(), str(path)]
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        print(f"FAIL {what}: the C compiler rejects {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
        return False
    return True


def check_signatures(path, entries, abi):
    lines = ["#include <Python.h>"]
    for index, entry in enumerate(entries):
        lines.append(f"static {entry.c_return} (*check_{index})({entry.c_params or 'void'}) = {entry.name};")
    path = Path(path).resolve()
    parts = path.relative_to(ROOT).parts if path.is_relative_to(ROOT) else path.parts[1:]
    label = "_".join(parts).removesuffix(".txt")
    return compile_check("\n".join(lines) + "\n", f"signatures_{abi}_{label}", SIGNATURES[abi])


def check_symbols(path, entries):
    missing = [entry.name for entry in entries if not hasattr(ctypes.pythonapi, entry.name)]
    for name in missing:
        print(f"FAIL {path}: `{name}` is not exported by Python {sys.version.split()[0]}")
    return not missing


CONST_LINE = re.compile(r"^pub const (\w+): (\w+) = (.+);\s*(?://.*)?$")


def read_consts():
    """The constants of consts.rt as (name, value); a value is an integer expression of literals."""
    consts = []
    for number, line in enumerate(CONSTS_RT.read_text().split("\n"), 1):
        match = CONST_LINE.match(line)
        if not match:
            if line.startswith("pub const"):
                sys.exit(f"{CONSTS_RT}:{number}: cannot read this constant (one per line, `pub const NAME: T = EXPR;`)")
            continue
        name, _, text = match.groups()
        try:
            value = eval(compile(ast.parse(text.replace("_", ""), mode="eval"), "<const>", "eval"), {"__builtins__": {}})
        except Exception as error:  # an expression that names another constant, for instance
            sys.exit(f"{CONSTS_RT}:{number}: `{text}` is not an integer expression of literals ({error})")
        consts.append((name, value))
    return consts


def check_consts(abi):
    lines = ["#include <Python.h>", "#include <structmember.h>",
             "#ifndef Py_READONLY  /* Python 3.11 has the member constants under their old names only */",
             "#define Py_T_OBJECT_EX T_OBJECT_EX", "#define Py_T_PYSSIZET T_PYSSIZET", "#define Py_READONLY READONLY", "#endif"]
    for name, value in read_consts():
        lines.append(f'_Static_assert((long long)({name}) == {value}LL, "{name} is not {value}");')
    return compile_check("\n".join(lines) + "\n", f"consts_{abi}", CONSTANTS[abi])


def lists_to_check(arguments, abi="abi3"):
    extra = sorted([*ROOT.glob("crates/*/csrc/abi.txt"), *ROOT.glob("examples/*/csrc/abi.txt")])
    named = [Path(argument).resolve() for argument in arguments]
    return [API_TXT] + [ABI3T_TXT] * (abi == "abi3t") + [path for path in extra if path not in named] + named


def main():
    arguments = sys.argv[1:]
    if not arguments or arguments[0] not in ("rt", "check", "names"):
        sys.exit(__doc__)
    command, rest = arguments[0], arguments[1:]

    if command == "rt":
        for path, text in generated().items():
            if rest == ["--stdout"]:
                sys.stdout.write(text)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                print(f"wrote {path.relative_to(ROOT)}")
        return 0

    abi = "abi3"
    if rest[:1] == ["--abi"]:
        if rest[1:2] not in (["abi3"], ["abi3t"]):
            sys.exit("--abi is abi3 or abi3t")
        abi, rest = rest[1], rest[2:]
    if abi == "abi3t" and command == "check" and sys.version_info < (3, 15):
        sys.exit(f"abi3t needs the headers of Python 3.15 or later, this is {sys.version.split()[0]}")

    if command == "names":
        for path in lists_to_check(rest, abi):
            for entry in read_list(path):
                print(entry.name)
        return 0

    ok = True
    total = 0
    for path in lists_to_check(rest, abi):
        entries = read_list(path)
        total += len(entries)
        ok &= check_mapping(path, entries)
        ok &= check_signatures(path, entries, abi)
        ok &= check_symbols(path, entries)
    for path, text in generated().items():
        if not path.exists() or path.read_text() != text:
            print(f"FAIL {path.relative_to(ROOT)} is not what `tools/pyapi_gen.py rt` writes: run it")
            ok = False
    ok &= check_consts(abi)
    if ok:
        what = f"the limited API {LIMITED_API}" if abi == "abi3" else "the stable ABI abi3t"
        print(f"ok: {total} functions match {what} of Python {sys.version.split()[0]}; "
              f"{len(read_consts())} constants match the headers; api.rt is current")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
