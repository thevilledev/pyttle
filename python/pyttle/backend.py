"""A project: a folder with pyproject.toml and rattle.toml. What the table [tool.pyttle] says, the build of its extension
through tools/pyext.py, and the archives that are made of it. At the end, the hooks of PEP 517 and PEP 660.

    [tool.pyttle]
    crate = "fastmath"             # the extension crate of rattle.toml; not needed if there is only one
    backend = "rustc"              # or "rattle"
    package = "python/fastmath"    # optional: a folder of Python files. It becomes the package `fastmath`, with the
                                   # extension in it. Without it, the extension is a top-level module.
"""

import argparse
import os
import platform
import re
import shutil
import subprocess
import sys
import tomllib
from contextlib import contextmanager
from pathlib import Path

from . import archive, notices
from .framework import FLAVORS, ROOT, BuildError, ManifestError, digest, files_below, pyext
from .metadata import Metadata
from .tags import ABI_TAGS, PLAIN, platform_tag

BACKENDS = {"rustc": "shadow", "rattle": "rattle"}  # what tools/pyext.py calls them
PROGRAMS = {"rustc": {"cargo": "Rust", "rustc": "Rust", "ar": "binutils"}, "rattle": {}}
COMMON_PROGRAMS = {"cc": "a C compiler", "nm": "binutils", "readelf": "binutils"}
SETTINGS = ("backend", "abi", "headers", "release")
FRAMEWORK_LINK = Path("build") / "pyttle"


class Options:
    """How to build: from the command line, or from the `-C KEY=VALUE` of pip and build."""

    def __init__(self, release, backend=None, abi=None, headers=None, python=None):
        self.release, self.backend, self.abi, self.headers, self.python = release, backend, abi, headers, python

    @classmethod
    def of_settings(cls, settings, release):
        settings = dict(settings or {})
        for key, value in settings.items():
            if key not in SETTINGS or not isinstance(value, str):
                raise BuildError(f"there is no setting `{key}`; pyttle knows {', '.join(SETTINGS)}, each given once")
        if "release" in settings:
            chosen = settings.pop("release").lower()
            if chosen not in ("true", "false"):
                raise BuildError("the setting `release` is true or false")
            release = chosen == "true"
        if settings.get("abi", "abi3") not in FLAVORS:
            raise BuildError(f"the setting `abi` is one of {', '.join(FLAVORS)}")
        return cls(release, **settings)


class Project:
    """The project in the current folder. The build runs there with relative paths, so that no path of this machine gets
    into the files that it makes."""

    def __init__(self):
        self.root = Path.cwd()
        self.metadata = Metadata(self.root)
        table = self.metadata.document.get("tool", {}).get("pyttle", {})
        for key, value in table.items():
            if key not in ("crate", "backend", "package") or not isinstance(value, str):
                self.metadata.fail(f"[tool.pyttle] has the keys crate, backend and package, all strings, and not `{key} = {value!r}`")
        if not Path("rattle.toml").is_file():
            raise BuildError(f"there is no rattle.toml in {self.root}: it names the project's crates")
        self.workspace = pyext.Workspace(Path("."))
        self.framework_crates = {name for name, spec in self.workspace.crates.items() if Path(spec["path"]).is_relative_to(ROOT)}
        self.crate = table.get("crate") or self.only_crate()
        self.backend = table.get("backend", "rustc")
        self.check_backend(self.backend)
        self.module = pyext.module_names(self.workspace, self.crate)[0]  # also says so if there is no such crate
        self.package = Path(table["package"]) if "package" in table else None
        if self.package:
            self.check_package()

    def only_crate(self):
        found = [name for name in self.workspace.crates if self.workspace.kind(name) == "pyext"]
        if len(found) != 1:
            self.metadata.fail(f"rattle.toml has {len(found)} extension crates (kind = \"pyext\"): name one as `crate` in [tool.pyttle]")
        return found[0]

    def check_backend(self, backend):
        if backend not in BACKENDS:
            raise BuildError(f"there is no backend `{backend}`; pyttle has {' and '.join(BACKENDS)}")

    def check_package(self):
        if not self.package.is_dir() or not self.package.resolve().is_relative_to(self.root) or self.package.resolve() == self.root:
            self.metadata.fail(f"`package`: {self.package} is no folder inside the project")
        if not self.package.name.isidentifier():
            self.metadata.fail(f"`package`: the folder's name is the package's, and {self.package.name} is no name for one")

    # ---- the extension ----

    def build(self, options):
        """Builds the extension and returns (the file, its flavor, the backend)."""
        backend = options.backend or self.backend
        self.check_backend(backend)
        self.check_machine(backend)
        python = pyext.interpreter(options.python or sys.executable)
        # Without --abi the wheel is for this interpreter: an error if there is no flavor that it can run.
        flavor = FLAVORS[options.abi] if options.abi else pyext.flavor_for(options, python)
        self.use_framework()
        known = Path("build") / f"pyttle-{backend}-{flavor}.sha256"
        args = argparse.Namespace(backend=BACKENDS[backend], release=options.release, abi=options.abi, headers=options.headers,
                                  python=[python.path], stack_size=None, foreign_stack=None, rattle=None, std=None,
                                  force=not self.framework_is_known(known, flavor))
        os.environ["PYTTLE_SCRATCH"] = str(self.root / "build" / "tmp")
        os.environ["CARGO_NET_OFFLINE"] = "true"  # there is nothing to download
        runner = pyext.Runner(self.workspace.root)
        file = pyext.build(self.workspace, runner, args, self.crate, flavor)
        known.write_text(digest())
        findings = pyext.abi_findings(self.workspace, self.crate, args.backend, flavor)
        if findings:
            raise BuildError(f"the module is not {flavor}, so no wheel can say so:\n  " + "\n  ".join(findings))
        return file, flavor, backend

    def check_machine(self, backend):
        if sys.platform != "linux" or platform.machine() != "x86_64":
            raise BuildError(f"pyttle builds for Linux on x86-64 only, and this is {sys.platform} on {platform.machine()}")
        for program, package in {**COMMON_PROGRAMS, **PROGRAMS[backend]}.items():
            if not shutil.which(program):
                raise BuildError(f"there is no `{program}` on PATH: install {package}. A project is built from source with a "
                                 f"C compiler and {'Rust (https://rustup.rs)' if backend == 'rustc' else 'Rattle'}; its wheels need neither")
        if backend == "rattle" and not os.access(pyext.rb.default_rattle(self.root), os.X_OK):
            raise BuildError("there is no Rattle compiler: name it with RATTLE, and its standard library with RATTLE_STD "
                             "(https://github.com/thevilledev/pyttle/blob/main/docs/building.md#the-rattle-backend)")

    def use_framework(self):
        """Reaches the crates that lie in this package through a link in build/: the Rattle compiler writes the paths of the
        source files into the module, and a package in a temporary folder has another path every time."""
        FRAMEWORK_LINK.parent.mkdir(exist_ok=True)
        if not FRAMEWORK_LINK.is_symlink() or FRAMEWORK_LINK.resolve() != ROOT:
            FRAMEWORK_LINK.unlink(missing_ok=True)
            FRAMEWORK_LINK.symlink_to(ROOT)
        linked = lambda path: str(FRAMEWORK_LINK / Path(path).relative_to(ROOT)) if Path(path).is_relative_to(ROOT) else path
        for spec in map(self.workspace.spec, self.framework_crates):
            spec.update(path=linked(spec["path"]), csrc=[linked(source) for source in spec.get("csrc", [])])

    def framework_is_known(self, known, flavor):
        """Whether the last build used the framework of now: `known` has its hash. The tools go by the times of files, which
        say little about a package: an installer may give a new version older ones."""
        if known.is_file() and known.read_text() == digest():
            return True
        # What makes the two backends compile the C files again.
        for path in [*flavor.beside(Path("build") / "shadow").glob("*/build.rs"),
                     *flavor.below(pyext.rb.default_out(self.workspace.root)).glob("*.image.names")]:
            path.unlink()
        return False

    # ---- archives ----

    def python_files(self):
        """The files of `package`, without extension modules that `pyttle develop` put there: {path in site-packages: file}."""
        files = files_below(self.package) if self.package else []
        return {path.relative_to(self.package.parent).as_posix(): path for path in files
                if not path.name.endswith(tuple(flavor.suffix for flavor in FLAVORS.values()))}

    def wheel(self, folder, options):
        file, flavor, backend = self.build(options)
        third, missing = notices.collect(backend, self.root)
        platform_name, problem, glibc = platform_tag(file, backend)
        place = f"{self.package.name}/" if self.package else ""
        name = archive.write_wheel(folder, self.metadata.stem, (*ABI_TAGS[flavor.name], platform_name),
                                   {**self.python_files(), f"{place}{file.name}": file}, self.metadata.info(third))
        say(f"{name}: built with {backend}, needs glibc 2.{glibc} or later" if glibc else f"{name}: built with {backend}")
        if problem:
            say(f"it is tagged {PLAIN} and not manylinux, because {problem}")
        if missing:
            say(f"WARNING: the wheel lacks {missing}. Add them before you give it to others")
        return name

    def editable(self, folder, options):
        """A wheel that only points here: to the folder of `package`, or to build/editable, where the extension is put. Each
        build replaces the extension there."""
        file, flavor, _ = self.build(options)
        home = self.package or Path("build") / "editable"
        archive.replace(home / file.name, file.read_bytes(), 0o755)
        on_path = self.root / (self.package.parent if self.package else home)
        return archive.write_wheel(folder, self.metadata.stem, (*ABI_TAGS[flavor.name], PLAIN),
                                   {f"__editable__.{self.metadata.stem}.pth": f"{on_path}\n"}, self.metadata.info())

    def sdist(self, folder):
        files = {path: self.root / path for path in self.source_files()}
        manifest = tomllib.loads(Path("rattle.toml").read_text(encoding="utf-8"))
        needed = [(path, "rattle.toml includes") for path in manifest.get("include", [])]
        for name in self.workspace.order(self.crate):
            if name not in self.framework_crates:
                source = self.workspace.root_file(name) or self.workspace.folder(name) / "src" / "lib.rt"
                needed += [(path, f"the crate `{name}` needs") for path in [source, *self.workspace.spec(name).get("csrc", [])]]
        needed += [(path, "[project] names") for path in self.metadata.license_files]
        needed += [(path, "the package has") for path in self.python_files().values()]
        for path, why in needed:
            if os.path.normpath(path) not in files:
                hint = " (pyttle's own crates need no include)" if why.endswith("includes") else ""
                raise BuildError(f"{why} {path}, which would not be in the sdist: it is outside the project, ignored by git, or missing{hint}")
        # A wheel can have more license files than the sdist knows of, which it has to say.
        return archive.write_sdist(folder, self.metadata.stem, {**files, "PKG-INFO": self.metadata.text(dynamic=["License-File"])})

    def source_files(self):
        """What goes into an sdist: all files of the project that git does not ignore, tracked or not. Without git, all files.
        Hidden ones, dist/, build/ and what builds leave elsewhere stay out."""
        listing = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True,
                                 text=True) if shutil.which("git") else None
        found = set(listing.stdout.split("\0")) if listing and listing.returncode == 0 else set()
        if "pyproject.toml" not in found:  # no repository, or one that ignores this folder
            found = set()
            for folder, folders, names in os.walk("."):
                folders[:] = [name for name in folders if not Path(folder, name, "pyvenv.cfg").exists()]
                found |= {os.path.normpath(os.path.join(folder, name)) for name in names}
        junk = lambda path: (path.parts[0] in ("build", "dist") or any(part.startswith(".") or part == "__pycache__" for part in path.parts)
                             or path.name.endswith((".pyc", *(flavor.suffix for flavor in FLAVORS.values()))))
        return sorted(name for name in found if name and not junk(Path(name)) and Path(name).is_file())


def say(text):
    print(f"pyttle: {text}", flush=True)


@contextmanager
def plain_errors():
    """Ends with a message instead of a traceback, for errors that are the project's or the machine's."""
    try:
        yield
    except ManifestError as error:
        sys.exit(f"pyttle: error: {error}")


# ---- PEP 517 and PEP 660: the installer calls these in the project's folder ---------------------------------------------


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    with plain_errors():
        return Project().wheel(wheel_directory, Options.of_settings(config_settings, release=True))


def build_editable(wheel_directory, config_settings=None, metadata_directory=None):
    with plain_errors():
        return Project().editable(wheel_directory, Options.of_settings(config_settings, release=False))


def build_sdist(sdist_directory, config_settings=None):
    with plain_errors():
        return Project().sdist(sdist_directory)


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    """What an installer wants to know before it builds."""
    with plain_errors():
        project = Project()
        backend = Options.of_settings(config_settings, release=True).backend or project.backend
        project.check_backend(backend)
        project.check_machine(backend)
        folder = f"{project.metadata.stem}.dist-info"
        for path, source in project.metadata.info(notices.collect(backend, project.root)[0]).items():
            archive.replace(Path(metadata_directory) / folder / path, archive.content(source)[0])
        return folder
