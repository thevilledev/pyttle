"""Real wheels: built from the starter project and two examples, on each backend and in each flavor, installed into clean
environments that have no compiler, and used there. Then the other ways to install a project.

`sh tools/check.sh` runs this file; plain pytest does not, since it takes minutes. $PACKAGING_BACKENDS names the backends
(default: shadow). The interpreters are those of python3.11 to python3.15t that are on PATH. Nothing is downloaded: pip runs
with PIP_NO_INDEX. The arrays are tested without NumPy where an interpreter has none.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build" / "tmp" / "pack aging"  # with a space, on purpose
sys.path[:0] = [str(ROOT / "python"), str(ROOT / "tests" / "tools")]
from pyttle.framework import FLAVORS, pyext  # noqa: E402
from pyttle.tags import ABI_TAGS  # noqa: E402
from test_package import check_record  # noqa: E402

BACKENDS = [{"shadow": "rustc"}.get(name, name) for name in os.environ.get("PACKAGING_BACKENDS", "shadow").split()]
VERSIONS = ["3.11", "3.12", "3.13", "3.14", "3.15", "3.15t"]
RUNS = {"abi3": ["3.11", "3.12", "3.13", "3.14", "3.15"], "abi3t": ["3.15", "3.15t"]}
PROJECTS = ["starter", "rolling", "isprime"]  # the starter; arrays; two crates
PYPROJECT = """\
[build-system]
requires = ["pyttle @ {url}"]
build-backend = "pyttle"
[project]
name = "{name}"
version = "1.0"
"""


def clean(**extra):
    drop = ("PYTHONPATH", "VIRTUAL_ENV", "PYEXT_OUT", "RATTLE_OUT", "SHADOW_TARGET_DIR", "PYEXT_BACKEND", "SOURCE_DATE_EPOCH")
    env = {key: value for key, value in os.environ.items() if key not in drop}
    return dict(env, PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1", **extra)


def run(*command, cwd=WORK, ok=True, env=None):
    result = subprocess.run([str(part) for part in command], cwd=cwd, env=env or clean(), capture_output=True, text=True, timeout=1800)
    if ok is not None:
        assert (result.returncode == 0) == ok, f"{command}\n{result.stdout[-4000:]}{result.stderr[-6000:]}"
    return result.stdout + result.stderr


def interpreter(version):
    python = shutil.which(f"python{version}")
    if python is None:
        pytest.skip(f"no python{version} on PATH")
    return python


def environment(name, python):
    """A new virtual environment; returns its Python."""
    folder = WORK / "env" / name
    shutil.rmtree(folder, ignore_errors=True)
    run(python, "-m", "venv", folder, cwd=ROOT)
    return folder / "bin" / "python"


@pytest.fixture(scope="session", autouse=True)
def work():
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)


@pytest.fixture(scope="session")
def with_pytest():
    """A folder for PYTHONPATH with the pure-Python packages of the pytest that runs now."""
    site, source = WORK / "pytest", Path(pytest.__file__).parents[1]
    site.mkdir()
    for package in pyext.PYTEST_PACKAGES:
        if (source / package).exists():
            (site / package).symlink_to(source / package)
    return str(site)


@pytest.fixture(scope="session")
def tool():
    """The Python of an environment that has pyttle, installed from this repository."""
    python = environment("tool", sys.executable)
    run(python, "-m", "pip", "install", ROOT)
    return python


@pytest.fixture(scope="session")
def projects(tool):
    """The projects' folders."""
    folders = {name: WORK / "projects" / name.replace("starter", "first-steps") for name in PROJECTS}
    run(tool, "-m", "pyttle", "new", folders["starter"])
    for name in PROJECTS[1:]:
        shutil.copytree(ROOT / "examples" / name, folders[name], ignore=shutil.ignore_patterns("__pycache__"))
        (folders[name] / "pyproject.toml").write_text(PYPROJECT.format(url=ROOT.as_uri(), name=name))
        crate = f'[crates.{name}]\npath = "."\ndeps = ["pyttle"]\nkind = "pyext"\n'
        if name == "isprime":
            crate = crate.replace('["pyttle"]', '["pyttle", "isprime_core"]') + '[crates.isprime_core]\npath = "core"\n'
        (folders[name] / "rattle.toml").write_text(crate)
    return folders


@pytest.fixture(scope="session")
def wheels(tool, projects):
    """(project, backend, flavor) -> the wheel; each is built once."""
    built = {}

    def make(name, backend, flavor):
        if (name, backend, flavor) not in built:
            headers = ["--headers", interpreter("3.15t")] if flavor == "abi3t" else []
            out = WORK / "wheels" / f"{name}-{backend}-{flavor}"
            run(tool, "-m", "pyttle", "build", "--wheel", "--backend", backend, "--abi", flavor, *headers, "--out", out, cwd=projects[name])
            built[name, backend, flavor], = out.iterdir()
        return built[name, backend, flavor]

    return make


@pytest.fixture(scope="session")
def environments():
    """version -> the Python of a clean environment, made once."""
    made = {}

    def get(version):
        if version not in made:
            made[version] = environment(version, interpreter(version))
        return made[version]

    return get


def without_compilers(**extra):
    empty = WORK / "nothing"
    empty.mkdir(exist_ok=True)
    env = {key: value for key, value in clean(**extra).items() if not key.startswith(("RATTLE", "CARGO", "RUST"))}
    return dict(env, PATH=str(empty))


@pytest.mark.parametrize("flavor, version", [(flavor, version) for flavor in FLAVORS for version in VERSIONS])
@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("name", PROJECTS)
def test_install_and_use(wheels, projects, environments, with_pytest, name, backend, flavor, version):
    """pip takes the wheel where it runs, and only there. It works without any compiler."""
    python, wheel = environments(version), wheels(name, backend, flavor)
    env = without_compilers(PYTHONPATH=with_pytest)
    if version not in RUNS[flavor]:
        assert "is not a supported wheel on this platform" in run(python, "-m", "pip", "install", wheel, ok=False, env=env)
        return
    run(python, "-m", "pip", "install", "--force-reinstall", wheel, env=env)
    module = {"starter": "first_steps"}.get(name, name)
    code = f"import sys, {module}; print({module}.__file__, getattr(sys, '_is_gil_enabled', lambda: True)())"
    assert run(python, "-W", "error", "-c", code, env=env).strip() == f"{python.parents[1]}/lib/python{version}/site-packages/{module}.{flavor}.so {'t' not in version}"
    tests = next(path for folder in (projects[name], projects[name] / "tests") for path in folder.glob("test_*.py"))
    assert " passed" in run(python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", WORK, tests, env=env)
    run(python, "-m", "pip", "uninstall", "-y", name.replace("starter", "first-steps"), env=env)


@pytest.mark.parametrize("flavor", FLAVORS)
@pytest.mark.parametrize("backend", BACKENDS)
def test_contents(tool, projects, wheels, backend, flavor):
    wheel = wheels("starter", backend, flavor)
    names = check_record(wheel)
    info = "first_steps-0.1.0.dist-info"
    assert names[0] == f"first_steps.{flavor}.so" and {f"{info}/METADATA", f"{info}/WHEEL", f"{info}/licenses/third-party/pyttle/NOTICE"} <= set(names)
    python, abi = ABI_TAGS[flavor]
    platform = wheel.stem.split("-")[-1]
    assert platform == "linux_x86_64" if backend == "rattle" else platform.startswith("manylinux_2_")
    with zipfile.ZipFile(wheel) as archive:
        assert archive.read(f"{info}/WHEEL").decode().splitlines()[3:] == [f"Tag: {python}-{part}-{platform}" for part in abi.split(".")]
        text = archive.read(f"{info}/METADATA").decode()
        assert text.startswith("Metadata-Version: 2.4\nName: first-steps\nVersion: 0.1.0\nSummary: ") and "\nRequires-Python: >=3.11\n" in text
        listed = {line.removeprefix("License-File: ") for line in text.splitlines() if line.startswith("License-File")}
        assert listed == {name.removeprefix(f"{info}/licenses/") for name in names if "/licenses/third-party/" in name}
        # no path of this machine
        for path in (str(ROOT), str(Path.home()), os.environ.get("RATTLE_STD", str(ROOT))):
            assert path.encode() not in archive.read(names[0]), path
    # the hook that tells an installer the metadata before the build says the same
    code = f"import pyttle; pyttle.prepare_metadata_for_build_wheel('build/hook', {{'backend': '{backend}'}})"
    run(tool, "-c", code, cwd=projects["starter"])
    assert (projects["starter"] / "build" / "hook" / info / "METADATA").read_text() == text
    if backend == "rustc" and Path(run("rustc", "--print", "sysroot").strip(), "share", "doc", "rust", "COPYRIGHT-library.html").is_file():
        assert "third-party/rust/COPYRIGHT-library.html" in listed and "third-party/rust/licenses/MIT.txt" in listed


@pytest.mark.parametrize("backend", BACKENDS)
def test_another_folder_gives_the_same_bytes(tool, wheels, projects, backend):
    """Built by pip in its isolated environment, from a copy elsewhere, against pyttle installed elsewhere."""
    first = wheels("starter", backend, "abi3")
    copy = WORK / "elsewhere" / backend
    shutil.copytree(projects["starter"], copy, ignore=shutil.ignore_patterns("build", "dist"))
    python = environment(f"wheel-{backend}", sys.executable)
    run(python, "-m", "pip", "wheel", "--no-deps", "-C", f"backend={backend}", "-C", "abi=abi3", "-w", copy / "out", copy)
    second, = (copy / "out").iterdir()
    assert second.name == first.name and hashlib.sha256(second.read_bytes()).digest() == hashlib.sha256(first.read_bytes()).digest()


def greeting(python, module="first_steps", env=None):
    return run(python, "-c", f"import {module}; print({module}.greet('you'))", cwd=WORK, env=env).strip()


def test_develop_and_rebuild(tool, projects, with_pytest):
    """`pyttle develop` in an environment of its own, tests, a change, and again; then the same with `pip install -e`."""
    folder = WORK / "develop" / "first-steps"
    shutil.copytree(projects["starter"], folder, ignore=shutil.ignore_patterns("build", "dist"))
    source = folder / "src" / "lib.rt"
    python = environment("develop", sys.executable)
    env = clean(VIRTUAL_ENV=str(python.parents[1]))
    assert "is installed in" in run(tool, "-m", "pyttle", "develop", cwd=folder / "src", env=env)  # found from below, too
    assert greeting(python) == "Hello, you!"
    assert " passed" in run(python, "-m", "pytest", "-q", "-p", "no:cacheprovider", cwd=folder, env=clean(PYTHONPATH=with_pytest))
    source.write_text(source.read_text().replace('"Hello, {}{}"', '"Good day, {}{}"'))
    run(tool, "-m", "pyttle", "develop", cwd=folder, env=env)
    assert greeting(python) == "Good day, you!"
    run(python, "-m", "pip", "uninstall", "-y", "first-steps")
    run(python, "-m", "pip", "install", "-e", folder)
    assert greeting(python) == "Good day, you!"
    source.write_text(source.read_text().replace('"Good day, {}{}"', '"Hi, {}{}"'))
    run(tool, "-m", "pyttle", "develop", cwd=folder, env=env)
    assert greeting(python) == "Hi, you!"
    # an error of the compiler ends it, and what was installed stays
    source.write_text(source.read_text().replace('"Hi, {}{}"', '"Hi, {}"'))
    assert "pyttle: error: command failed" in run(tool, "-m", "pyttle", "develop", cwd=folder, env=env, ok=False)
    assert greeting(python) == "Hi, you!"


def test_a_package_with_python_files(tool, projects):
    """Python code, stubs and py.typed beside the extension, in a wheel and in development."""
    folder = WORK / "mixed"
    shutil.copytree(projects["starter"], folder, ignore=shutil.ignore_patterns("build", "dist", "tests"))
    for path, old, new in (("rattle.toml", 'kind = "pyext"', 'kind = "pyext"\nmodules = ["_native"]'),
                           ("src/lib.rt", 'PyInit_first_steps, "first_steps"', 'PyInit__native, "_native"'),
                           ("pyproject.toml", 'backend = "rustc"', 'backend = "rustc"\npackage = "python/first_steps"')):
        (folder / path).write_text((folder / path).read_text().replace(old, new))
    package = folder / "python" / "first_steps"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("from ._native import Circle, greet\n")
    (package / "_native.pyi").write_text("def greet(name: str, punctuation: str = ...) -> str: ...\n")
    (package / "py.typed").write_text("")
    python = environment("mixed", sys.executable)
    run(tool, "-m", "pyttle", "develop", cwd=folder, env=clean(VIRTUAL_ENV=str(python.parents[1])))
    (package / "more.py").write_text("from . import greet\nmore = greet('more')\n")  # no new build for Python code
    code = "import first_steps.more as m, first_steps._native as n; print(m.more, n.__name__)"
    assert run(python, "-c", code).strip() == "Hello, more! first_steps._native"
    run(tool, "-m", "pyttle", "build", cwd=folder)
    wheel, = (folder / "dist").glob("*.whl")
    names = [name for name in check_record(wheel) if "dist-info" not in name]
    assert names == [f"first_steps/{name}" for name in ("__init__.py", "_native.abi3.so", "_native.pyi", "more.py", "py.typed")]
    with tarfile.open(next((folder / "dist").glob("*.tar.gz"))) as sdist:
        assert not [name for name in sdist.getnames() if name.endswith(".so")] and "first_steps-0.1.0/python/first_steps/_native.pyi" in sdist.getnames()
    run(python, "-m", "pip", "install", "--force-reinstall", wheel)
    where = run(python, "-c", "import first_steps; print(first_steps.__file__, first_steps.greet('you'))").strip()
    assert where.endswith("/site-packages/first_steps/__init__.py Hello, you!")


def test_the_sdist_builds(tool, projects):
    """An sdist of the project with two crates holds both, and pip builds it."""
    folder = projects["isprime"]
    run(tool, "-m", "pyttle", "build", "--sdist", cwd=folder)
    python = environment("sdist", sys.executable)
    run(python, "-m", "pip", "install", folder / "dist" / "isprime-1.0.tar.gz")
    assert run(python, "-c", "import isprime; print(isprime.is_prime(97))").strip() == "True"


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_new_version_of_pyttle_is_noticed(projects, backend):
    """Even if its files are older than the last build, as those of an installer can be."""
    python = environment("version", sys.executable)
    run(python, "-m", "pip", "install", ROOT)
    folder = WORK / "version" / backend
    shutil.copytree(projects["starter"], folder, ignore=shutil.ignore_patterns("build", "dist"))
    build = lambda: run(python, "-m", "pyttle", "develop", "--backend", backend, cwd=folder, env=clean(VIRTUAL_ENV=str(python.parents[1])))
    build()
    shim, = python.parents[1].glob("lib/python*/site-packages/pyttle/framework/crates/pyttle/csrc/pyshim.c")
    shim.write_text(shim.read_text() + "\nconst char pytl_test_marker[] = \"another version\";\n")
    os.utime(shim, (10**9, 10**9))
    build()
    assert b"another version" in (folder / "build" / "editable" / "first_steps.abi3.so").read_bytes()
    # and it goes without a trace
    run(python, "-m", "pip", "uninstall", "-y", "pyttle")
    assert not list(python.parents[1].glob("lib/python*/site-packages/pyttle*"))


@pytest.mark.skipif(shutil.which("git") is None, reason="no git")
def test_from_a_git_url(projects):
    folder = WORK / "repository"
    shutil.copytree(projects["starter"], folder, ignore=shutil.ignore_patterns("build", "dist"))
    for command in (["init", "-q"], ["add", "."], ["-c", "user.name=x", "-c", "user.email=x@example.org", "-c", "commit.gpgsign=false", "commit", "-qm", "x"]):
        run("git", *command, cwd=folder)
    python = environment("git", sys.executable)
    run(python, "-m", "pip", "install", f"first-steps @ git+{folder.as_uri()}")
    assert greeting(python) == "Hello, you!"


def test_pip_shows_what_is_missing(projects):
    """The message of the backend is what pip prints, without a traceback of it."""
    python = environment("missing", sys.executable)
    text = run(python, "-m", "pip", "install", projects["starter"], ok=False, env=without_compilers())
    assert "pyttle: error: there is no `cc` on PATH: install a C compiler" in text and "Traceback" not in text


@pytest.mark.skipif(shutil.which("uv") is None, reason="no uv")
@pytest.mark.parametrize("version", VERSIONS)
def test_uv_chooses_the_right_wheel(wheels, environments, version):
    """From a folder with both flavors, as from an index."""
    links = WORK / "links"
    links.mkdir(exist_ok=True)
    for flavor in FLAVORS:
        shutil.copy(wheels("starter", "rustc", flavor), links)
    python = environments(version)
    run("uv", "--no-cache", "pip", "install", "--no-index", "--find-links", links, "--python", python, "first-steps")
    assert run(python, "-c", "import first_steps; print(first_steps.__file__)").strip().endswith(".abi3t.so" if version in RUNS["abi3t"] else ".abi3.so")
    run("uv", "pip", "uninstall", "--python", python, "first-steps")
