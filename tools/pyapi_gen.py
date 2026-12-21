#!/usr/bin/env python3
"""The C-API import list of pyttle.

`crates/pyttle/api/api.txt` names every CPython function that pyttle imports, one per line:

    group | C return | name | C params | Rattle params | Rattle return | notes

    tools/pyapi_gen.py rt               write crates/pyttle_ffi/src/api.rt from it
    tools/pyapi_gen.py check [FILE..]   verify the list, the generated file and the constants
    tools/pyapi_gen.py names [FILE..]   print the function names (what `pyext.py abi` allows)

`check` proves, with the headers and the library of the Python that runs it:
  * every function exists in the limited API of 3.11 with exactly the C type written here (a C file that
    assigns each function to a pointer of that type, compiled with -Werror=incompatible-pointer-types);
  * the Rattle column spells that C type, parameter by parameter;
  * every name is an exported symbol of the running interpreter;
  * crates/pyttle_ffi/src/api.rt is what `rt` would write;
  * every constant of crates/pyttle_ffi/src/consts.rt has the value of the C macro of the same name.
FILE arguments are `abi.txt` lists of extensions with C files of their own (same format, checked the same
way); every `crates/*/csrc/abi.txt` and `examples/*/csrc/abi.txt` is included without being named.
"""

import ast
import ctypes
import re
import subprocess
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_TXT = ROOT / "crates" / "pyttle" / "api" / "api.txt"
API_RT = ROOT / "crates" / "pyttle_ffi" / "src" / "api.rt"
CONSTS_RT = ROOT / "crates" / "pyttle_ffi" / "src" / "consts.rt"
LIMITED_API = "0x030B0000"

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
}

# Types of the Rattle side that a declaration may name, and where api.rt finds them.
FFI_TYPES = ["PyMethodDef", "PyModuleDef", "PyObject", "PyThreadState", "PyTypeObject", "PyType_Spec", "Py_buffer"]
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


def render_rt(entries):
    used = "\n".join(entry.rattle() for entry in entries)
    ffi_types = [name for name in FFI_TYPES if re.search(rf"\b{name}\b", used)]
    c_types = [name for name in C_TYPES if re.search(rf"\b{name}\b", used)]
    lines = [
        "// GENERATED from api/api.txt by tools/pyapi_gen.py rt. Do not edit: change api.txt and run it again.",
        "//",
        f"// The {len(entries)} functions of CPython's stable ABI (3.11) that pyttle imports. Every one is a real",
        "// exported symbol: no macro, no variadic function, no data symbol.",
        "",
        f"use super::{{{', '.join(ffi_types)}}};",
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


def compile_check(source, what):
    """Compiles `source` (syntax and types only) against the limited API. Returns True when it is accepted."""
    scratch = ROOT / "build" / "tmp" / "pyapi_gen"
    scratch.mkdir(parents=True, exist_ok=True)
    path = scratch / f"{what}.c"
    path.write_text(source)
    command = ["cc", "-fsyntax-only", "-Wall", "-Wextra", "-Wno-unused-variable", "-Werror=incompatible-pointer-types",
               f"-DPy_LIMITED_API={LIMITED_API}", "-I", include_dir(), str(path)]
    done = subprocess.run(command, capture_output=True, text=True)
    if done.returncode != 0:
        sys.stderr.write(done.stderr)
        print(f"FAIL {what}: the C compiler rejects {path.relative_to(ROOT)}")
        return False
    return True


def check_signatures(path, entries):
    lines = ["#include <Python.h>"]
    for index, entry in enumerate(entries):
        lines.append(f"static {entry.c_return} (*check_{index})({entry.c_params or 'void'}) = {entry.name};")
    path = Path(path).resolve()
    parts = path.relative_to(ROOT).parts if path.is_relative_to(ROOT) else path.parts[1:]
    label = "_".join(parts).removesuffix(".txt")
    return compile_check("\n".join(lines) + "\n", "signatures_" + label)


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


def check_consts():
    lines = ["#include <Python.h>", "#include <structmember.h>",
             "#ifndef Py_READONLY  /* Python 3.11 has the member constants under their old names only */",
             "#define Py_T_OBJECT_EX T_OBJECT_EX", "#define Py_T_PYSSIZET T_PYSSIZET", "#define Py_READONLY READONLY", "#endif"]
    for name, value in read_consts():
        lines.append(f'_Static_assert((long long)({name}) == {value}LL, "{name} is not {value}");')
    return compile_check("\n".join(lines) + "\n", "consts")


def lists_to_check(arguments):
    extra = sorted([*ROOT.glob("crates/*/csrc/abi.txt"), *ROOT.glob("examples/*/csrc/abi.txt")])
    named = [Path(argument).resolve() for argument in arguments]
    return [API_TXT] + [path for path in extra if path not in named] + named


def main():
    arguments = sys.argv[1:]
    if not arguments or arguments[0] not in ("rt", "check", "names"):
        sys.exit(__doc__)
    command, rest = arguments[0], arguments[1:]

    if command == "rt":
        text = render_rt(read_list(API_TXT))
        if rest == ["--stdout"]:
            sys.stdout.write(text)
        else:
            API_RT.parent.mkdir(parents=True, exist_ok=True)
            API_RT.write_text(text)
            print(f"wrote {API_RT.relative_to(ROOT)}")
        return 0

    if command == "names":
        for path in lists_to_check(rest):
            for entry in read_list(path):
                print(entry.name)
        return 0

    ok = True
    total = 0
    for path in lists_to_check(rest):
        entries = read_list(path)
        total += len(entries)
        ok &= check_mapping(path, entries)
        ok &= check_signatures(path, entries)
        ok &= check_symbols(path, entries)
    if not API_RT.exists() or API_RT.read_text() != render_rt(read_list(API_TXT)):
        print(f"FAIL {API_RT.relative_to(ROOT)} is not what `tools/pyapi_gen.py rt` writes: run it")
        ok = False
    ok &= check_consts()
    if ok:
        print(f"ok: {total} functions match the limited API {LIMITED_API} of Python {sys.version.split()[0]}; "
              f"{len(read_consts())} constants match the headers; api.rt is current")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
