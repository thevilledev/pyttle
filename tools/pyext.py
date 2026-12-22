#!/usr/bin/env python3
"""Builds, tests and audits Python extension crates (`kind = "pyext"` in rattle.toml) on either backend.

    tools/pyext.py build  NAME.. [--backend shadow|rattle] [--release]     -> build/py/<backend>/MODULE.abi3.so
    tools/pyext.py build  NAME.. --abi abi3t ..                      -> build/py/<backend>-abi3t/MODULE.abi3t.so
    tools/pyext.py test   NAME.. [--backend ..] [--release] [--checked] [--python PATH].. [-- pytest args]
    tools/pyext.py abi    NAME.. [--backend ..]                            symbol audit of the built file
    tools/pyext.py check-macros NAME..                                     size of each binding-macro invocation
    (--dry-run on any of them prints the commands instead of running them)

NAME is a crate, or a folder: every extension crate at or below it (`tools/pyext.py test examples`). MODULE is
the first entry of the crate's `modules` key (default: the crate name). The workspace is the nearest rattle.toml
at or above the current folder, else this repository's; `build/` is made beside it.

--abi is the flavor (tools/flavors.py): abi3 for the regular builds of CPython 3.11 and later, abi3t for CPython 3.15
and later, free-threaded builds included. By default it is the one made for the interpreter: abi3t for a
free-threaded one, else abi3. `build` goes by the Python that runs this script, `test` by each --python, so one run
can test abi3 on some and abi3t on others. The headers are those of the running Python if they serve for the flavor,
else of the first --python or python3.X on PATH that has such; --headers PYTHON chooses one.

shadow (the default, or $PYEXT_BACKEND): rustc and cargo through `tools/shadow.py`, then the cdylib is copied to
build/py/shadow/MODULE.abi3.so.
rattle: `tools/rattle-build`'s per-crate steps, then `link_pyext` below: `rattle imports`, one `cc -shared` of
the imports object with every `csrc` file into an image, `rattle link --image` with the crate's stack sizes.

test runs the crate's test_*.py files (in its folder and its tests/ folder, and in tests/py/NAME of the
workspace), then the checks every extension gets: tests/py/test_abi.py, and tests/py/test_demo.py if the crate
has a demo.py. Each file runs in its own process, with PYTHONPATH=build/py/<backend>. A file whose process dies
of SIGILL or SIGTRAP is reported as a Rattle panic or stack overflow (how the Rattle runtime ends on either).
The interpreter is --python, else $PYTHON_REF, else the one running this script. --python may be repeated: the same
built file is then tested on each. An interpreter needs pytest, and one that has none gets the pure-Python test
packages of $PYTHON_REF or of the running interpreter (never numpy).
"""

import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))  # also when loaded by file path
from flavors import ABI3, ABI3T, FLAVORS, Interpreter  # noqa: E402

SHARED_TESTS = TOOLS.parent / "tests" / "py"  # run for every extension, of this workspace or another
PLUGIN = TOOLS / "pytest_plugin"  # a folder of its own, so that a test process sees no other tool on its path
LIMITED_API_LINE = "#define Py_LIMITED_API 0x030B0000"
# How a C file that has code for abi3t alone may start instead. (One that starts with the line above is compiled for abi3t
# too, against the API of 3.11.)
LIMITED_API_LINES = ["#ifndef Py_TARGET_ABI3T", LIMITED_API_LINE, "#endif"]
DEFAULT_STACK, DEFAULT_FOREIGN_STACK = 16777216, 4194304
MAX_ITEMS, MAX_INVOCATION_BYTES, DEFAULT_MACRO_STEPS = 40, 32768, 4194304
BINDING_MACROS = ("pyfunctions", "pyclass", "pymethods")

# Symbols the abi audit accepts besides api.txt and the abi.txt files: the shims' own data and calls.
SHIM_DATA = {"_Py_NoneStruct", "_Py_TrueStruct", "_Py_FalseStruct", "_Py_NotImplementedStruct", "_Py_EllipsisObject", "Py_Version"}
SHIM_IMPORTS = {"PyModule_Create2", "PyType_GetSlot", "PyType_GenericAlloc", "PyErr_NoMemory", "PyEval_SaveThread",
                "PyEval_RestoreThread", "Py_DecRef", "PyThreadState_Get", "PyInterpreterState_Get",
                "PyInterpreterState_GetDict", "PySys_GetObject", "PyGILState_GetThisThreadState"}
SHIM_IMPORTS_ABI3T = {"PyModule_New", "PyModule_SetDocString", "PyObject_GetTypeData_DuringGC", "PyDict_SetDefaultRef",
                      "PyType_GetBaseByToken_DuringGC", "Py_GetConstantBorrowed"}
WEAK = {"Py_IsFinalizing", "_Py_IsFinalizing", "PyGILState_Check", "PyUnstable_ThreadState_SetStackProtection",
        "PyUnstable_ThreadState_ResetStackProtection", "PyThreadState_GetUnchecked", "_PyThreadState_UncheckedGet"}
DATA_PATTERN = re.compile(r"PyExc_\w+|Py\w*_Type")
PYTEST_PACKAGES = ["pytest", "_pytest", "pluggy", "iniconfig", "packaging", "pygments", "py.py"]


def py_root(root):
    """Folder of the built modules, one sub-folder per backend: $PYEXT_OUT (a private one for parallel
    builds), else build/py."""
    return Path(os.environ["PYEXT_OUT"]).resolve() if os.environ.get("PYEXT_OUT") else Path(root) / "build" / "py"


def _load(name, path):
    import importlib.machinery
    import importlib.util

    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    sys.modules[name] = module
    loader.exec_module(module)
    return module


sys.modules.setdefault("pyext", sys.modules[__name__])
rb = _load("rattle_build", TOOLS / "rattle-build")
BuildError, ManifestError, Runner, Workspace = rb.BuildError, rb.ManifestError, rb.Runner, rb.Workspace


def pyext_spec(workspace, name):
    spec = workspace.spec(name)
    if spec.get("kind", "lib") != "pyext":
        raise BuildError(f"`{name}` is not a pyext crate (kind = \"{spec.get('kind', 'lib')}\")")
    return spec


def crates_named(workspace, names):
    """The extension crates that the command line names, folders expanded, without repeats."""
    found = []
    for name in names:
        folder = Path(name).resolve()
        if name in workspace.crates:
            pyext_spec(workspace, name)
            matches = [name]
        else:
            matches = [crate for crate in workspace.crates if workspace.kind(crate) == "pyext"
                       and workspace.folder(crate).resolve().is_relative_to(folder)] if folder.is_dir() else []
        if not matches:
            raise BuildError(f"`{name}` is neither a crate of {workspace.root / 'rattle.toml'} nor a folder with a pyext crate")
        found += [crate for crate in matches if crate not in found]
    return found


def module_names(workspace, name):
    modules = pyext_spec(workspace, name).get("modules") or [name]
    return [str(module) for module in modules]


def output_path(workspace, name, backend, flavor=ABI3):
    return flavor.beside(py_root(workspace.root) / backend) / f"{module_names(workspace, name)[0]}{flavor.suffix}"


def interpreter(path):
    try:
        return Interpreter.of(path)
    except OSError as error:
        raise BuildError(str(error))


def flavor_for(args, python):
    """--abi, else what the interpreter needs; an error if it cannot run that."""
    flavor = FLAVORS[args.abi] if args.abi else python.flavor()
    if python.loads(flavor):
        return flavor
    if flavor.free_threaded:
        why = ("a free-threaded build before 3.15 has no stable ABI" if python.free_threaded
               else "abi3t needs CPython 3.15 or later")
    else:
        why = "a free-threaded build does not load abi3" if python.free_threaded else "pyttle needs CPython 3.11 or later"
    raise BuildError(f"{python} cannot run a module for {flavor}: {why}")


def headers_for(args, flavor):
    """The interpreter whose Python.h serves for this flavor."""
    if args.headers:
        chosen = interpreter(shutil.which(args.headers) or args.headers)
        if not chosen.compiles(flavor):
            raise BuildError(f"--headers: {chosen} " + (f"has no Python.h in {chosen.include}" if not chosen.has_headers()
                                                        else f"has no headers for {flavor}"))
        return chosen
    running = interpreter(sys.executable)
    if running.compiles(flavor):
        return running
    for name in [*(args.python or []), *(f"python3.{minor}{t}" for minor in range(15, 20) for t in ("t", ""))]:
        found = shutil.which(name)
        if found and interpreter(found).compiles(flavor):
            return interpreter(found)
    if running.loads(flavor):
        raise BuildError(f"no Python.h in {running.include}: install the development headers of {sys.executable} "
                         f"(Debian and Ubuntu: python3-dev)")
    needed = "CPython 3.15 or later" if flavor.free_threaded else "a regular build of CPython 3.11 or later"
    raise BuildError(f"{flavor} needs the headers of {needed}, and {running} is not: name one with --headers PYTHON")


# ---- build -------------------------------------------------------------------------------------------------


def undeclared_unsafe(workspace, name):
    """Why the compiler cannot vouch for this extension without a GIL, as `file:line: what`, or None. pyttle's own crates
    are left out."""
    lint = _load("lint_rt", TOOLS / "lint_rt.py")
    for crate in workspace.order(name):
        if crate in ("pyttle", "pyttle_ffi"):
            continue
        for source in workspace.spec(crate).get("csrc", []):
            return f"{source}: a C file"
        for path in workspace.sources(crate):
            code, _ = lint.mask(path.read_text(encoding="utf-8", errors="replace"))
            for m in re.finditer(r"\bunsafe\b", code):
                if not code[: m.start()].rstrip().endswith("#["):  # #[unsafe(no_mangle)]
                    return f"{path}:{code.count(chr(10), 0, m.start()) + 1}: `unsafe`"
    return None


def check_gil_used(workspace, name):
    """abi3t: a module says by default that it works without the GIL, on the word of the compiler. Code that no compiler
    checks needs the word of its author: `gil_used = ..` in every `pymodule!`."""
    lint = _load("lint_rt", TOOLS / "lint_rt.py")
    silent = []
    for path in workspace.sources(name):
        code, _ = lint.mask(path.read_text(encoding="utf-8", errors="replace"))
        for m in re.finditer(r"\bpymodule\s*!\s*\(", code):
            if not re.search(r"\bgil_used\s*=", code[m.end() : matching(code, m.end() - 1)]):
                silent.append(f"{path}:{code.count(chr(10), 0, m.start()) + 1}")
    found = undeclared_unsafe(workspace, name) if silent else None
    if found:
        raise BuildError(f"{found}, which the compiler cannot check for threads. Say in `pymodule!` ({', '.join(silent)}) "
                         f"whether `{name}` works without the GIL: `gil_used = false` if you made sure of it, `gil_used = "
                         f"true` if not (docs/guide/threads.md)")


def api_check(workspace, runner, name, flavor, headers):
    """pyapi_gen.py check, for extensions built on pyttle (on either backend: the import list is shared), with
    the abi.txt files of an extension outside this repository."""
    if "pyttle" in workspace.order(name):
        lists = [source.parent / "abi.txt" for source in workspace.csrc(name)]
        extra = [path for path in lists if path.is_file() and not path.is_relative_to(TOOLS.parent)]
        runner.run([headers.path, TOOLS / "pyapi_gen.py", "check", *([] if flavor.default else ["--abi", flavor]), *extra])


def build_shadow(workspace, runner, name, release, flavor, headers):
    pyext_spec(workspace, name)
    chosen = os.environ.get("SHADOW_TARGET_DIR")
    env = dict(os.environ)
    if chosen:
        chosen = Path(chosen) if Path(chosen).is_absolute() else workspace.root / chosen
        env["SHADOW_TARGET_DIR"] = str(chosen)
    target = flavor.below(chosen) if chosen else flavor.beside(workspace.root / "build" / "shadow") / "target"
    options = ["--release"] if release else []
    if not flavor.default:
        options += ["--abi", flavor]
    if headers.path != sys.executable:
        options += ["--include", headers.include]
    runner.run([sys.executable, TOOLS / "shadow.py", *options, "build", name], env=env)
    built = target / ("release" if release else "debug") / f"lib{name}.so"
    destination = output_path(workspace, name, "shadow", flavor)
    runner.mkdir(destination.parent)
    if runner.dry_run:
        runner.emit(f"cp {shlex.quote(runner.show(built))} {shlex.quote(runner.show(destination))}")
        return destination
    if not built.is_file():
        raise BuildError(f"cargo did not leave {built}")
    # Replace rather than overwrite: a process that has the old file mapped keeps a valid copy.
    temporary = destination.with_name(destination.name + ".tmp")
    shutil.copy2(built, temporary)
    os.replace(temporary, destination)
    return destination


def link_pyext(name, objects, out_dir, release, *, runner=None, rattle=None, work_dir=None, workspace=None,
               stack=None, foreign_stack=None, flavor=ABI3, include=None):
    """The extension tail of a Rattle build (recipe C): imports object, image, `link --image`.

    `objects` are the crate objects in link order (or the one whole-program object of a release build);
    the result is `out_dir/MODULE` with the flavor's suffix. `include` is the folder of Python.h. `release` changes nothing here: the objects carry the level.
    The image is relinked only when the import/export names, the Python headers or a C file change."""
    workspace = workspace or Workspace()
    runner = runner or Runner(workspace.root)
    rattle = Path(rattle) if rattle else rb.default_rattle(workspace.root)
    work = Path(work_dir) if work_dir else rb.default_out(workspace.root)
    spec = pyext_spec(workspace, name)
    stack = stack or int(spec.get("stack", DEFAULT_STACK))
    foreign_stack = foreign_stack or int(spec.get("foreign_stack", DEFAULT_FOREIGN_STACK))
    include = include or interpreter(sys.executable).include
    output = Path(out_dir) / f"{module_names(workspace, name)[0]}{flavor.suffix}"
    imports, image, names = work / f"{name}.imports.o", work / f"{name}.image.so", work / f"{name}.image.names"
    csrc = workspace.csrc(name)
    runner.note(f"extension {name}: imports, image, link -> {runner.show(output)}")
    runner.mkdir(work)
    runner.run([rattle, "imports", "--crate-name", name, "--output", imports, *objects])
    symbols = "" if runner.dry_run else subprocess.run(["nm", "-P", imports], capture_output=True, text=True).stdout
    symbols = "\n".join(sorted(line.split()[0] for line in symbols.splitlines() if line.strip()))
    current = "\n".join([symbols, str(include), *flavor.defines, *map(str, csrc)])
    fresh = not runner.dry_run and names.is_file() and names.read_text() == current and rb.up_to_date([image], csrc)
    if fresh:
        runner.note(f"image unchanged: {runner.show(image)}")
    else:
        runner.run([os.environ.get("CC", "cc"), "-shared", "-fPIC", "-O2", "-Wall", "-Wextra", "-Wl,-z,nodelete",
                    *flavor.defines, f"-I{include}", imports, *csrc, "-o", image])
        if not runner.dry_run:
            names.write_text(current)
    runner.mkdir(output.parent)
    runner.run([rattle, "link", "--unproved", "--crate-name", name, "--image", image, "--stack-size", stack,
                "--foreign-stack", foreign_stack, "--output", output, *objects])
    return output


def build(workspace, runner, args, name, flavor=None):
    pyext_spec(workspace, name)
    flavor = flavor or FLAVORS[args.abi or interpreter(sys.executable).flavor().name]
    headers = headers_for(args, flavor)
    if flavor.free_threaded:
        check_gil_used(workspace, name)
    api_check(workspace, runner, name, flavor, headers)
    if args.backend == "shadow":
        return build_shadow(workspace, runner, name, args.release, flavor, headers)
    options = {"stack": args.stack_size, "foreign_stack": args.foreign_stack, "include": headers.include}
    builder = rb.Builder(workspace, runner, args.rattle, args.std, None, args.release, args.force, options, flavor)
    return builder.build(name)


# ---- abi -------------------------------------------------------------------------------------------------


def listed_names(path):
    """Function names of an api.txt / abi.txt list: the third `|` field, or a bare name per line."""
    names = set()
    for line in Path(path).read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        fields = [field.strip() for field in line.split("|")]
        name = fields[2] if len(fields) >= 3 else fields[0]
        if re.fullmatch(r"\w+", name):
            names.add(name)
    return names


def allowed_symbols(workspace, name, flavor):
    allowed = SHIM_DATA | SHIM_IMPORTS | WEAK | (SHIM_IMPORTS_ABI3T if flavor is ABI3T else set())
    if "pyttle" in workspace.order(name):
        allowed |= listed_names(workspace.folder("pyttle") / "api" / "api.txt")
        if flavor is ABI3T:
            allowed |= listed_names(workspace.folder("pyttle") / "api" / "api_abi3t.txt")
    for source in workspace.csrc(name):
        if (source.parent / "abi.txt").is_file():
            allowed |= listed_names(source.parent / "abi.txt")
    return allowed


def nm_names(path, *flags):
    result = subprocess.run(["nm", "-D", "--format=posix", *flags, path], capture_output=True, text=True)
    if result.returncode != 0:
        raise BuildError(f"nm failed on {path}: {result.stderr.strip()}")
    return {line.split()[0].split("@")[0] for line in result.stdout.splitlines() if line.strip()}


def abi_findings(workspace, name, backend, flavor=ABI3):
    """Problems of the built file; empty when it passes."""
    findings = []
    for source in workspace.csrc(name):
        if not source.is_file():
            findings.append(f"{source}: missing C source")
            continue
        lines = [line.strip() for line in source.read_text(errors="replace").split("\n", 3)[:3]]
        if lines[0] != LIMITED_API_LINE and lines != LIMITED_API_LINES:
            findings.append(f"{source}: the first line must be `{LIMITED_API_LINE}` (else the file is not abi3)")
    built = output_path(workspace, name, backend, flavor)
    if not built.is_file():
        return findings + [f"{built}: not built (tools/pyext.py build {name} --backend {backend} --abi {flavor})"]
    allowed = allowed_symbols(workspace, name, flavor)
    for symbol in sorted(nm_names(built, "--undefined-only")):
        if symbol.startswith(("Py", "_Py")) and symbol not in allowed and not DATA_PATTERN.fullmatch(symbol):
            findings.append(f"{built.name}: imports `{symbol}`, which is not in api.txt, an abi.txt or the shim allow-list")
    defined = nm_names(built, "--defined-only")
    for module in module_names(workspace, name):
        for hook in ["PyInit_"] + ["PyModExport_"] * flavor.free_threaded:
            if f"{hook}{module}" not in defined:
                findings.append(f"{built.name}: does not export `{hook}{module}`")
    return findings


def abi(workspace, runner, args, name):
    flavor = FLAVORS[args.abi or interpreter(sys.executable).flavor().name]
    built = output_path(workspace, name, args.backend, flavor)
    if runner.dry_run:
        for flags in ("--undefined-only", "--defined-only"):
            runner.emit(f"nm -D --format=posix {flags} {shlex.quote(runner.show(built))}")
        return 0
    findings = abi_findings(workspace, name, args.backend, flavor)
    for finding in findings:
        print(f"abi: {finding}")
    if not findings:
        print(f"abi: {runner.show(built)} ok")
    return 1 if findings else 0


# ---- check-macros ----------------------------------------------------------------------------------------


def matching(code, opened):
    pairs, depth = {"(": ")", "[": "]", "{": "}"}, 0
    for index in range(opened, len(code)):
        if code[index] in pairs:
            depth += 1
        elif code[index] in ")]}":
            depth -= 1
            if depth == 0:
                return index
    return len(code) - 1


def macro_invocations(path):
    """(line, macro, glue module, items, bytes) of every binding-macro call in a file, outside macro_rules!."""
    lint = _load("lint_rt", TOOLS / "lint_rt.py")
    text = path.read_text(encoding="utf-8", errors="replace")
    code, _ = lint.mask(text)
    definitions = []
    for m in re.finditer(r"\bmacro_rules\s*!\s*\w+\s*([({\[])", code):
        definitions.append((m.start(), matching(code, m.end() - 1)))
    found = []
    for m in re.finditer(r"\b(" + "|".join(BINDING_MACROS) + r")\s*!\s*([({\[])", code):
        if any(start <= m.start() <= end for start, end in definitions):
            continue
        close = matching(code, m.end() - 1)
        body = code[m.end() : close]
        glue = re.search(r"\bmod\s+(\w+)\s*;", body)
        size = len(text[m.start() : close + 1].encode("utf-8"))
        found.append((text.count("\n", 0, m.start()) + 1, m.group(1), glue.group(1) if glue else "?",
                      len(re.findall(r"\bfn\b", body)), size))
    return found


def check_macros(workspace, runner, args, name):
    """At most 40 functions or methods and 32 KiB per invocation: the size up to which the Rattle compiler's
    default macro expansion limits were measured to suffice."""
    problems, count = 0, 0
    for crate in workspace.order(name):
        for path in workspace.sources(crate):
            for line, macro, glue, items, size in macro_invocations(path):
                count += 1
                charge = items * size + 700 * items * items
                verdict = []
                if items > MAX_ITEMS:
                    verdict.append(f"more than {MAX_ITEMS} items")
                if size > MAX_INVOCATION_BYTES:
                    verdict.append(f"more than {MAX_INVOCATION_BYTES} bytes")
                problems += bool(verdict)
                print(f"{runner.show(path)}:{line}: {macro}! {glue}: {items} items, {size} bytes, "
                      f"charge about {charge} of {DEFAULT_MACRO_STEPS}" + (f": {', '.join(verdict)}" if verdict else ""))
    print(f"check-macros: {count} invocation{'s' * (count != 1)}, {problems} over the limits", file=sys.stderr)
    return 1 if problems else 0


# ---- test ------------------------------------------------------------------------------------------------


def test_pythons(args):
    """The interpreters that run the tests: every --python, else $PYTHON_REF, else this one."""
    pythons = []
    for python in args.python or [os.environ.get("PYTHON_REF") or sys.executable]:
        found = shutil.which(python)
        if not found:
            raise BuildError(f"{'--python ' if args.python else 'PYTHON_REF='}{python} does not exist")
        pythons.append(found)
    return pythons


def pytest_site(workspace, python):
    """None if `python` has pytest, else a folder with the pure-Python test packages of an interpreter that does."""
    where = "import os, pytest; print(os.path.dirname(os.path.dirname(pytest.__file__)))"
    if subprocess.run([python, "-c", where], capture_output=True).returncode == 0:
        return None
    for other in (os.environ.get("PYTHON_REF"), sys.executable):
        result = subprocess.run([other, "-c", where], capture_output=True, text=True) if other else None
        if result and result.returncode == 0:
            packages = Path(result.stdout.strip())
            break
    else:
        raise BuildError(f"{python} has no pytest: install it (`{python} -m pip install pytest`), or set PYTHON_REF "
                         f"to an interpreter that has it")
    site = workspace.root / "build" / "tmp" / "pyext-pytest-site"
    site.mkdir(parents=True, exist_ok=True)
    for package in PYTEST_PACKAGES:
        link, source = site / package, packages / package
        if source.exists() and not link.exists():
            link.symlink_to(source)
    return site


def describe(status):
    if status in (132, -4):
        return "Rattle panic (SIGILL)"
    if status in (133, -5):
        return "Rattle stack overflow (SIGTRAP)"
    if status < 0:
        return f"killed by signal {-status}"
    return f"failed (pytest status {status})"


def test_files(workspace, name):
    crate = workspace.folder(name)
    folders = [crate, crate / "tests", workspace.root / "tests" / "py" / name]
    files = [path for folder in folders if folder.is_dir() for path in sorted(folder.glob("test_*.py"))]
    return files + [SHARED_TESTS / "test_abi.py"] + [SHARED_TESTS / "test_demo.py"] * (crate / "demo.py").is_file()


def test(workspace, runner, args, name):
    pyext_spec(workspace, name)
    pythons = test_pythons(args)
    flavors = {python: flavor_for(args, interpreter(python)) for python in pythons}
    if not args.no_build:
        for flavor in dict.fromkeys(flavors.values()):
            build(workspace, runner, args, name, flavor)
    failed = [python for python in pythons if test_on(workspace, runner, args, name, python, flavors[python]) != 0]
    if len(pythons) > 1 and not runner.dry_run:
        print(f"pyext test: {name}: ok on {len(pythons) - len(failed)} of {len(pythons)} interpreters"
              + (f"; failed on {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


def test_on(workspace, runner, args, name, python, flavor):
    files = test_files(workspace, name)
    paths = [output_path(workspace, name, args.backend, flavor).parent, PLUGIN]
    site = None if runner.dry_run else pytest_site(workspace, python)
    paths += [site] if site else []
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, paths)), PYEXT_NAME=name,
               PYEXT_BACKEND=args.backend, PYEXT_ABI=flavor.name, PYEXT_WORKSPACE=str(workspace.root))
    env.pop("PYTTLE_CHECKED", None)
    if args.checked:
        env["PYTTLE_CHECKED"] = "1"
    results = []
    for path in files:
        command = [python, "-X", "faulthandler", "-m", "pytest", "-q", "-p", "pyext_plugin", "-p", "no:cacheprovider",
                   "--rootdir", workspace.root, path, *args.pytest_args]
        if runner.dry_run:
            prefix = f"PYTHONPATH={shlex.quote(env['PYTHONPATH'])} " + ("PYTTLE_CHECKED=1 " if args.checked else "")
            runner.emit(prefix + " ".join(shlex.quote(runner.show(arg)) for arg in command))
            continue
        status = subprocess.call([str(arg) for arg in command], cwd=workspace.root, env=env)
        results.append((path, status))
    failed = [(path, status) for path, status in results if status not in (0, 5)]
    for path, status in results:
        state = "ok" if status == 0 else "no tests" if status == 5 else describe(status)
        print(f"pyext test: {runner.show(path)}: {state}")
    if results:
        print(f"pyext test: {name} ({args.backend}, {flavor}{', checked' if args.checked else ''}, {python}): "
              f"{len(results) - len(failed)} of {len(results)} files passed")
    return 1 if failed else 0


# ---- command line ----------------------------------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(description="build, test and audit pyext crates")
    parser.add_argument("command", choices=["build", "test", "abi", "check-macros"])
    parser.add_argument("names", nargs="+", metavar="NAME", help="an extension crate of rattle.toml, or a folder of them")
    parser.add_argument("--backend", choices=["shadow", "rattle"], default=os.environ.get("PYEXT_BACKEND") or "shadow",
                        help="default: $PYEXT_BACKEND, else shadow (rustc)")
    parser.add_argument("--abi", choices=list(FLAVORS),
                        help="the flavor: abi3, or abi3t for CPython 3.15 and later, also free-threaded (default: by the interpreter)")
    parser.add_argument("--headers", metavar="PYTHON", help="the interpreter whose Python.h the C files get")
    parser.add_argument("--release", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="print the commands instead of running them")
    parser.add_argument("--checked", action="store_true", help="test: run with PYTTLE_CHECKED=1")
    parser.add_argument("--python", action="append",
                        help="test: an interpreter, may be repeated (default: $PYTHON_REF, else this one)")
    parser.add_argument("--no-build", action="store_true", help="test: use the file that is already built")
    parser.add_argument("--stack-size", type=int, help=f"rattle: link option (default: the manifest's `stack`, else {DEFAULT_STACK})")
    parser.add_argument("--foreign-stack", type=int, help=f"rattle: link option (default: `foreign_stack`, else {DEFAULT_FOREIGN_STACK})")
    parser.add_argument("--rattle", help="rattle: the compiler (default: $RATTLE, else build/rattle/compiler/rattle)")
    parser.add_argument("--std", help="rattle: the prebuilt standard library (default: $RATTLE_STD, else build/rattle/std)")
    parser.add_argument("--force", action="store_true", help="rattle: run every step even when up to date")
    parser.add_argument("--no-nice", action="store_true", help="do not run commands under nice -n 15")
    argv = list(sys.argv[1:] if argv is None else argv)
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    args.pytest_args = argv[split + 1 :]  # test: arguments for pytest
    if args.pytest_args and args.command != "test":
        parser.error("extra arguments are only passed on by `test`")
    try:
        workspace = Workspace()
        runner = Runner(workspace.root, dry_run=args.dry_run, nice=not args.no_nice)
        names = crates_named(workspace, args.names)
        if args.command == "build":
            for name in names:
                built = build(workspace, runner, args, name)
                if not args.dry_run:
                    print(f"pyext: {runner.show(built)}", file=sys.stderr)
            return 0
        command = {"test": test, "abi": abi, "check-macros": check_macros}[args.command]
        failed = [name for name in names if command(workspace, runner, args, name) != 0]
        if len(names) > 1:
            print(f"pyext {args.command}: {len(names) - len(failed)} of {len(names)} extensions ok"
                  + (f"; failed: {', '.join(failed)}" if failed else ""))
        return 1 if failed else 0
    except ManifestError as error:
        print(f"pyext: error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
