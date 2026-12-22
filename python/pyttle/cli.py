"""The command `pyttle`.

    pyttle new PATH       a project that builds: a crate with a function and a class, pyproject.toml, a test
    pyttle develop        builds the extension and installs the project into the active virtual environment
    pyttle build          makes a wheel and an sdist in dist/

`develop` and `build` work on the project of the current folder (the nearest pyproject.toml at or above it).
"""

import argparse
import importlib.metadata
import json
import keyword
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__
from .backend import BACKENDS, Options, Project, plain_errors, say
from .framework import FLAVORS, HERE, ROOT, BuildError, files_below, pyext
from .metadata import NAME, normalized

URL = "https://github.com/thevilledev/pyttle"
TEMPLATE = HERE / "template"  # a project named `starter`
RUST_NAMES = {"alloc", "core", "proc_macro", "std", "test", "pyttle", "pyttle_ffi", "starter"}


def requirement():
    """How a new project gets the pyttle that runs now: by the URL or folder that it was installed from (PEP 610)."""
    try:
        origin = importlib.metadata.distribution("pyttle").read_text("direct_url.json")
    except importlib.metadata.PackageNotFoundError:
        origin = None
        if (ROOT / "pyproject.toml").is_file():  # a checkout, not installed
            return f"pyttle @ {ROOT.as_uri()}"
    if origin is None:
        return f"pyttle @ git+{URL}"
    origin = json.loads(origin)
    vcs = origin.get("vcs_info")
    return f"pyttle @ {vcs['vcs']}+{origin['url']}@{vcs['commit_id']}" if vcs else f"pyttle @ {origin['url']}"


def new(args):
    folder = Path(args.path)
    name = args.name or folder.resolve().name
    module = normalized(name).replace("-", "_")
    if not NAME.fullmatch(name) or not module.isidentifier() or keyword.iskeyword(module):
        raise BuildError(f"`{name}` is no name for a project: use letters, digits, `-` and `_`, with a letter first")
    if module in RUST_NAMES or module in sys.stdlib_module_names:
        raise BuildError(f"`{module}` is taken by a module of Python or a crate: choose another name")
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise BuildError(f"{folder} exists already")
    wanted = args.pyttle or requirement()
    for path in files_below(TEMPLATE):
        target = folder / str(path.relative_to(TEMPLATE)).replace("starter", module).replace("gitignore", ".gitignore")
        text = path.read_text(encoding="utf-8").replace("pyttle @ URL", wanted).replace('name = "starter"', f'name = "{name}"')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text.replace("starter", module), encoding="utf-8")
    say(f"made {folder}. Next: cd {folder} && pyttle develop")
    if "file:" in wanted:
        say(f"its pyproject.toml takes pyttle from {wanted.partition('@')[2].strip()}: before others build the project, name a URL that they can reach")


def environment_python():
    """The interpreter of the active virtual environment."""
    if os.environ.get("VIRTUAL_ENV"):
        python = Path(os.environ["VIRTUAL_ENV"]) / "bin" / "python"
        if not python.exists():
            raise BuildError(f"VIRTUAL_ENV names {python.parents[1]}, which has no bin/python")
        return str(python)
    if sys.prefix != sys.base_prefix:
        return sys.executable
    raise BuildError("no virtual environment is active: make one with `python3 -m venv .venv` and activate it with `. .venv/bin/activate`")


def installer(python):
    if subprocess.run([python, "-c", "import pip"], capture_output=True).returncode == 0:
        return [python, "-m", "pip", "--disable-pip-version-check", "install", "--quiet"]
    if shutil.which("uv"):
        return ["uv", "pip", "install", "--quiet", "--python", python]
    raise BuildError(f"{python} has no pip, and there is no uv on PATH: one of them has to install the project")


def run(command):
    if subprocess.call(command) != 0:
        raise BuildError(f"command failed: {' '.join(command)}")


def develop(args):
    python = environment_python()
    pyext.flavor_for(args, pyext.interpreter(python))  # an error if it cannot run the module
    install = installer(python)
    project = Project()
    with tempfile.TemporaryDirectory() as folder:
        wheel = project.editable(folder, Options(args.release, args.backend, args.abi, args.headers, python))
        if project.metadata.dependencies:
            run([*install, *project.metadata.dependencies])
        run([*install, "--no-deps", "--no-index", "--force-reinstall", str(Path(folder) / wheel)])
    say(f"{project.metadata.name} {project.metadata.version} is installed in {Path(python).parents[1]} "
        f"({args.backend or project.backend}, {'release' if args.release else 'development'} build). Run this again after a change to Rattle code")


def build(args):
    project = Project()
    out = Path(args.out)
    if args.wheel or not args.sdist:
        for abi in dict.fromkeys(args.abi or [None]):
            say(str(out / project.wheel(out, Options(args.release, args.backend, abi, args.headers))))
    if args.sdist or not args.wheel:
        say(str(out / project.sdist(out)))


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pyttle", description="Python extension modules in Rattle: start, build and package them")
    parser.add_argument("--version", action="version", version=f"pyttle {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("new", help="start a project")
    one.add_argument("path", help="the folder to make; its name is the project's")
    one.add_argument("--name", help="another name for the project")
    one.add_argument("--pyttle", metavar="REQUIREMENT", help="how pyproject.toml names pyttle (default: where this pyttle came from)")
    for name, release, text in (("develop", False, "build, and install into the active virtual environment"),
                                ("build", True, "make a wheel and an sdist")):
        one = commands.add_parser(name, help=text)
        one.add_argument("--release", action=argparse.BooleanOptionalAction, default=release, help=f"optimize (default: {'yes' if release else 'no'})")
        one.add_argument("--backend", choices=list(BACKENDS), help="the compiler (default: pyproject.toml's, else rustc)")
        one.add_argument("--abi", choices=list(FLAVORS), action="append" if name == "build" else "store",
                         help="abi3, or abi3t for free-threaded Python (default: by the interpreter)" + "; repeat it for both" * (name == "build"))
        one.add_argument("--headers", metavar="PYTHON", help="the interpreter whose Python.h the C files get")
    one.add_argument("--wheel", action="store_true", help="only the wheel")
    one.add_argument("--sdist", action="store_true", help="only the sdist")
    one.add_argument("--out", default="dist", metavar="DIR", help="default: dist")
    args = parser.parse_args(argv)
    with plain_errors():
        if args.command != "new":
            here = Path.cwd()
            folder = next((folder for folder in [here, *here.parents] if (folder / "pyproject.toml").is_file()), None)
            if folder is None:
                raise BuildError(f"there is no pyproject.toml in {here} or above it: start a project with `pyttle new NAME`")
            os.chdir(folder)
        {"new": new, "develop": develop, "build": build}[args.command](args)
    return 0
