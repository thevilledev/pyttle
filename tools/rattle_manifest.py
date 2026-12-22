"""rattle.toml: where a workspace is, and which crates it has. Shared by shadow.py, rattle-build and pyext.py.

    include = ["../pyttle/rattle.toml"]    # optional: take the crates of other manifests that are needed

    [crates.hello]
    path = "hello"                 # the crate's folder; its root file is src/lib.rt (src/main.rt for a bin)
    deps = ["pyttle"]            # direct dependencies
    kind = "pyext"                 # "lib" (default), "bin" or "pyext"
    modules = ["hello"]            # pyext: Python module names (default: the crate name); the first names the file
    csrc = ["hello/csrc/shim.c"]   # C sources; a pyext links those of every crate below it
    stack = 16777216               # pyext: linker options of the Rattle build, in bytes
    foreign_stack = 4194304
    max_lines = 6000               # tools/lint_rt.py: a higher size limit for this crate
    proved = true                  # lib: tools/prove.py proves it; the builds ignore this

    [package]
    license = "Apache-2.0"         # copied into the generated Cargo manifests

Paths are relative to the manifest that names them. The crates `pyttle` and `pyttle_ffi` need no include: if no manifest has
them, they are those that lie beside these tools.
"""

import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MANIFEST = "rattle.toml"
FRAMEWORK = ("pyttle", "pyttle_ffi")


class ManifestError(Exception):
    pass


def find_root(start=None):
    """The workspace: the nearest folder at or above the current one that has a rattle.toml, else this repository."""
    start = Path(start or Path.cwd()).resolve()
    for folder in [start, *start.parents]:
        if (folder / MANIFEST).is_file():
            return folder
    return REPO


def load(root):
    """The crates of `root`/rattle.toml as name -> entry. Crates of included manifests have absolute paths, and
    only those that this manifest's own crates need are kept. An own crate wins over an included one of its name."""
    root = Path(root)
    own, included = _read(root / MANIFEST, ())
    crates = dict(own)
    pending = [dep for spec in own.values() for dep in spec.get("deps", [])]
    while pending:
        name = pending.pop()
        if name in FRAMEWORK and name not in crates and name not in included:
            included.update({crate: spec for crate, spec in _included(REPO / MANIFEST, ()).items() if crate in FRAMEWORK})
        if name not in crates and name in included:
            crates[name] = included[name]
            pending += included[name].get("deps", [])
    return crates


def _read(path, parents):
    """(the manifest's own crates, the crates of the manifests it includes)."""
    path = path.resolve()
    if path in parents:
        raise ManifestError(f"{path}: the manifest includes itself")
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise ManifestError(f"cannot read {path}: {error}")
    own = data.get("crates", {})
    package_license = data.get("package", {}).get("license")
    for name, spec in own.items():
        spec.setdefault("path", f"crates/{name}")
        if package_license:
            spec.setdefault("license", package_license)
    included = {}
    for item in data.get("include", []):
        included.update(_included(path.parent / item, (*parents, path)))
    return own, included


def _included(path, parents):
    """The crates of an included manifest and of those that it includes, with absolute paths."""
    folder, found = path.parent, {}
    theirs, below = _read(path, parents)
    for name, spec in {**below, **theirs}.items():
        spec = dict(spec, path=str((folder / spec["path"]).resolve()))
        if "csrc" in spec:
            spec["csrc"] = [str((folder / source).resolve()) for source in spec["csrc"]]
        found[name] = spec
    return found


def closure(crates, name):
    """The crate and everything below it, each after its dependencies (depth first, in manifest order)."""
    if name not in crates:
        raise ManifestError(f"no crate named `{name}` in {MANIFEST}")
    done, placed, stack, active = set(), [], [(name, iter(crates[name].get("deps", [])))], [name]
    while stack:
        current, pending = stack[-1]
        for dep in pending:
            if dep not in crates:
                raise ManifestError(f"no crate named `{dep}` in {MANIFEST} (a dependency of `{current}`)")
            if dep in active:
                raise ManifestError(f"dependency cycle: {' -> '.join(active[active.index(dep):] + [dep])}")
            if dep not in done:
                stack.append((dep, iter(crates[dep].get("deps", []))))
                active.append(dep)
                break
        else:
            stack.pop()
            active.pop()
            if current not in done:
                done.add(current)
                placed.append(current)
    return placed


def c_sources(root, crates, name):
    """The C files of the crate and of every crate below it."""
    found = []
    for crate in closure(crates, name):
        for source in crates[crate].get("csrc", []):
            path = Path(root) / source
            if path not in found:
                found.append(path)
    return found
