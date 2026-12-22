"""The package `pyttle` (python/pyttle), as far as it needs no compiler: metadata, tags, archives, what goes into an sdist,
new projects, and what is refused. tests/packaging builds and installs real wheels."""

import base64
import csv
import email
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))
import pyttle  # noqa: E402
from pyttle import _self, archive, backend, cli, metadata, notices, tags  # noqa: E402
from pyttle.framework import BuildError  # noqa: E402
import rattle_manifest  # noqa: E402


@pytest.fixture()
def project(tmp_path, monkeypatch):
    """Writes a pyproject.toml with this [project] table, and goes there."""
    def make(text="", tool="", **files):
        (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "Some.Name"\nversion = "1.2rc1"\n{text}\n[tool.pyttle]\n{tool}\n')
        for name, content in {"rattle.toml": '[crates.some_name]\npath = "."\ndeps = ["pyttle"]\nkind = "pyext"\n', "src/lib.rt": "", **files}.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(content)
        monkeypatch.chdir(tmp_path)
        return tmp_path

    return make


# ---- metadata --------------------------------------------------------------------------------------------------------


def test_metadata(project):
    root = project('''
description = "What it does"
readme = "README.md"
requires-python = ">=3.11"
license = "MIT"
authors = [{ name = "A. Person", email = "a@example.org" }, { name = "B" }, { email = "c@example.org" }]
keywords = ["one", "two"]
classifiers = ["Topic :: Software Development"]
dependencies = ["numpy>=2; python_version < '3.15'"]
import-names = ["some_name"]
[project.optional-dependencies]
Test_Extra = ["pytest", "x>1; os_name == 'posix' or os_name == 'nt'", "y @ https://example.org/a;b.whl ; os_name == 'posix'",
              "z @ https://example.org/z.whl"]
[project.urls]
Home = "https://example.org"
[project.scripts]
some = "some_name:main"
[project.entry-points."a.group"]
plug = "some_name"
''', **{"README.md": "# Ünicode\n\nText\n", "LICENSE": "terms"})
    found = metadata.Metadata(root)
    assert found.stem == "some_name-1.2rc1"
    read = email.message_from_string(found.text(["third-party/x"]))
    assert dict(read.items()) | {"Requires-Dist": 0, "License-File": 0} == {
        "Metadata-Version": "2.5", "Name": "Some.Name", "Version": "1.2rc1", "Summary": "What it does", "Keywords": "one,two",
        "Author": "B", "Author-email": '"A. Person" <a@example.org>, c@example.org', "License-Expression": "MIT", "License-File": 0,
        "Classifier": "Topic :: Software Development", "Project-URL": "Home, https://example.org", "Requires-Python": ">=3.11",
        "Requires-Dist": 0, "Provides-Extra": "test-extra", "Import-Name": "some_name", "Description-Content-Type": "text/markdown"}
    assert read.get_all("License-File") == ["LICENSE", "third-party/x"]
    assert read.get_all("Requires-Dist") == [
        "numpy>=2; python_version < '3.15'", "pytest; extra == 'test-extra'",
        "x>1; (os_name == 'posix' or os_name == 'nt') and extra == 'test-extra'",
        "y @ https://example.org/a;b.whl ; (os_name == 'posix') and extra == 'test-extra'", "z @ https://example.org/z.whl ; extra == 'test-extra'"]
    assert read.get_payload() == "# Ünicode\n\nText\n"
    assert found.entry_points() == "[console_scripts]\nsome = some_name:main\n\n[a.group]\nplug = some_name\n"
    requirements = pytest.importorskip("packaging.requirements")
    for item in read.get_all("Requires-Dist"):
        requirements.Requirement(item)
    parsed = pytest.importorskip("packaging.metadata")
    if hasattr(parsed.RawMetadata, "import_names") or "import_names" in parsed.RawMetadata.__annotations__:
        assert parsed.Metadata.from_email(found.text().encode()).name == "Some.Name"


@pytest.mark.parametrize("text, message", [
    ('homepage = "x"', "no key `homepage`"), ('dynamic = ["version"]', "`version` is dynamic"), ('keywords = "x"', "`keywords` has the wrong type"),
    ('dependencies = [1]', "must be a list of strings"), ('description = "a\\nb"', "one line"), ('readme = "README"', "neither .md"),
    ('readme = "gone.md"', "gone.md does not exist"), ('readme = "../README.md"', "outside the project"),
    ('readme = { file = "a.md" }', "content-type"), ('license = { text = "a", file = "b" }', "either `text` or `file`"),
    ('license-files = ["gone*"]', "nothing matches `gone*`"), ('license-files = ["../LICENSE"]', "leads out of the project"),
    ('authors = [{ nick = "x" }]', "each of `authors`"), ('authors = [{ email = "no" }]', "not an e-mail address"),
    ('[project.entry-points.console_scripts]\na = "b"', "[project.scripts]"),
])
def test_metadata_that_is_refused(project, text, message):
    root = project(text)
    with pytest.raises(BuildError, match=re.escape(message)):
        metadata.Metadata(root).text()


def test_versions():
    for version in ("1.0", "0", "2026.12", "1!2.0a1.post3.dev4+local.1"):
        assert metadata.VERSION.fullmatch(version), version
    for version in ("1.0-1", "v1", "01.0", "1.0alpha1", "1.0.RC1", "", "1.0\n"):
        assert not metadata.VERSION.fullmatch(version), version


def test_who_lists_the_licenses_of_others(project):
    """A wheel always has them. METADATA may only name them if the project leaves license files to its backend."""
    own = 'license-files = ["LICENSE"]'
    for text, listed in (("", True), (own, False), (f'{own}\ndynamic = ["license-files"]', True)):
        found = metadata.Metadata(project(text, LICENSE="terms"))
        info = found.info({"third-party/x": "their terms"})
        assert info["licenses/third-party/x"] == "their terms" and "licenses/LICENSE" in info
        assert ("License-File: third-party/x" in info["METADATA"]) == listed


# ---- tags ------------------------------------------------------------------------------------------------------------


def dump(*versions, libraries=("libc.so.6",), note=""):
    """What readelf prints, as far as it matters."""
    needed = "".join(f" 0x1 (NEEDED)             Shared library: [{library}]\n" for library in libraries)
    names = "".join(f"  0x0010:   Name: {version}  Flags: none  Version: 2\n" for version in versions)
    return (f"{needed}\nVersion definition section '.gnu.version_d' contains 1 entry:\n  0x0: Rev: 1  Name: demo.abi3.so\n\n"
            f"Version needs section '.gnu.version_r' contains 1 entry:\n{names}\n\n{note}\n")


@pytest.mark.parametrize("text, backend, tag", [
    (dump("GLIBC_2.2.5", "GLIBC_2.9", "GLIBC_2.34"), "rustc", "manylinux_2_34_x86_64"),
    (dump("GLIBC_2.2.5"), "rustc", "manylinux_2_17_x86_64"),  # Rust supports nothing older
    (dump("GLIBC_2.18", "GCC_4.2.0", libraries=("libc.so.6", "libgcc_s.so.1", "ld-linux-x86-64.so.2")), "rustc", "manylinux_2_18_x86_64"),
    (dump("GLIBC_2.4", "GLIBC_ABI_DT_RELR"), "rustc", "manylinux_2_36_x86_64"),
    (dump("GLIBC_2.4", "GCC_12.0.0"), "rustc", "linux_x86_64"),
    (dump("GLIBC_PRIVATE"), "rustc", "linux_x86_64"),
    (dump("GLIBC_2.4", libraries=("libc.so.6", "libssl.so.3")), "rustc", "linux_x86_64"),
    (dump(libraries=("libc.musl-x86_64.so.1",)), "rustc", "linux_x86_64"),
    (dump(libraries=()), "rustc", "linux_x86_64"),
    (dump("GLIBC_2.4", note="      Properties: x86 ISA needed: x86-64-baseline"), "rustc", "manylinux_2_17_x86_64"),
    (dump("GLIBC_2.4", note="      Properties: x86 ISA needed: x86-64-baseline, x86-64-v2"), "rustc", "linux_x86_64"),
    (dump("GLIBC_2.4"), "rattle", "linux_x86_64"),  # its code uses AVX2
])
def test_platform_tag(text, backend, tag):
    found, problem, _ = tags.judge(text, backend)
    assert found == tag and (problem is None) == tag.startswith("manylinux")


def test_platform_tag_of_a_real_file(tmp_path):
    (tmp_path / "a.c").write_text("#include <string.h>\nvoid *f(void *a, void *b, size_t n) { return memcpy(a, b, n); }\n")
    subprocess.run(["cc", "-shared", "-fPIC", "-fno-builtin", tmp_path / "a.c", "-o", tmp_path / "a.so"], check=True)
    assert tags.platform_tag(tmp_path / "a.so", "rustc") == ("manylinux_2_17_x86_64", None, 17)
    with pytest.raises(BuildError, match="readelf failed"):
        tags.platform_tag(tmp_path / "gone.so", "rustc")


def test_the_tags_mean_what_they_should():
    """`packaging`, whose rules pip follows, on interpreters that need not exist here."""
    packaging = pytest.importorskip("packaging.tags")
    if not hasattr(packaging, "_abi3t_applies"):
        pytest.skip("this `packaging` is older than abi3t")
    runs = {f"3.{minor}{t}": {str(tag) for tag in packaging.cpython_tags((3, minor), [f"cp3{minor}{t}"], ["linux_x86_64"])}
            for minor, t in ((10, ""), (11, ""), (14, ""), (15, ""), (16, ""), (14, "t"), (15, "t"), (16, "t"))}
    for flavor, expected in (("abi3", {"3.11", "3.14", "3.15", "3.16"}), ("abi3t", {"3.15", "3.16", "3.15t", "3.16t"})):
        wheel = {str(tag) for tag in packaging.parse_tag("-".join((*tags.ABI_TAGS[flavor], "linux_x86_64")))}
        assert {name for name, supported in runs.items() if supported & wheel} == expected


# ---- archives --------------------------------------------------------------------------------------------------------


def check_record(path):
    """RECORD names every file of the wheel once, with its hash and size."""
    with zipfile.ZipFile(path) as wheel:
        names = wheel.namelist()
        record = next(name for name in names if name.endswith(".dist-info/RECORD"))
        rows = list(csv.reader(io.StringIO(wheel.read(record).decode())))
        assert sorted(row[0] for row in rows) == sorted(names) and len(set(names)) == len(names)
        for name, digest, size in rows:
            data = wheel.read(name)
            expected = "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            assert (digest, size) == (("", "") if name == record else (expected, str(len(data))))
        return names


def test_a_wheel(tmp_path, monkeypatch):
    program = tmp_path / "x.so"
    program.write_bytes(b"\x7fELF")
    program.chmod(0o755)
    make = lambda folder: archive.write_wheel(tmp_path / folder, "a-1", ("cp315", "abi3.abi3t", "linux_x86_64"),
                                              {"z,1.py": "z", "x.so": program}, {"METADATA": "Name: a\n"})
    name = make("one")
    assert name == "a-1-cp315-abi3.abi3t-linux_x86_64.whl"
    assert check_record(tmp_path / "one" / name)[-3:] == ["a-1.dist-info/METADATA", "a-1.dist-info/WHEEL", "a-1.dist-info/RECORD"]
    with zipfile.ZipFile(tmp_path / "one" / name) as wheel:
        assert wheel.read("a-1.dist-info/WHEEL").decode().splitlines() == [
            "Wheel-Version: 1.0", f"Generator: pyttle {pyttle.__version__}", "Root-Is-Purelib: false", "Tag: cp315-abi3-linux_x86_64",
            "Tag: cp315-abi3t-linux_x86_64"]
        assert [wheel.getinfo(path).external_attr >> 16 for path in ("x.so", "z,1.py")] == [0o100755, 0o100644]
        assert wheel.getinfo("x.so").date_time == (1980, 1, 1, 0, 0, 0)
    os.utime(program, (1, 1))
    make("two")
    assert (tmp_path / "one" / name).read_bytes() == (tmp_path / "two" / name).read_bytes()
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")
    make("three")
    with zipfile.ZipFile(tmp_path / "three" / name) as wheel:
        assert {entry.date_time for entry in wheel.infolist()} == {(2023, 11, 14, 22, 13, 20)}


def test_an_sdist(project):
    root = project("", **dict.fromkeys((
        "python/pack/__init__.py", "csrc/a.c", "tests/test_a.py", "data/build/keep",
        ".secret", "build/x", "dist/x", "venv/pyvenv.cfg", "venv/x", "src/__pycache__/x.pyc", "python/pack/some_name.abi3.so"), ""))
    name = backend.build_sdist(root / "dist")
    assert name == "some_name-1.2rc1.tar.gz"
    first = (root / "dist" / name).read_bytes()
    with tarfile.open(root / "dist" / name) as sdist:
        assert sdist.getnames() == [f"some_name-1.2rc1/{path}" for path in (
            "PKG-INFO", "csrc/a.c", "data/build/keep", "pyproject.toml", "python/pack/__init__.py", "rattle.toml", "src/lib.rt",
            "tests/test_a.py")]
        assert "Dynamic: License-File\n" in sdist.extractfile("some_name-1.2rc1/PKG-INFO").read().decode()
    backend.build_sdist(root / "dist")
    assert (root / "dist" / name).read_bytes() == first


@pytest.mark.skipif(shutil.which("git") is None, reason="no git")
def test_an_sdist_in_a_repository_has_what_git_does_not_ignore(project):
    root = project("", **{".gitignore": "notes\n", "notes": "", "tracked": "", "new": ""})
    subprocess.run(["git", "init", "-q"], check=True)
    subprocess.run(["git", "add", "tracked", "src"], check=True)
    assert backend.Project().source_files() == ["new", "pyproject.toml", "rattle.toml", "src/lib.rt", "tracked"]
    (root / ".gitignore").write_text("src\n")
    subprocess.run(["git", "rm", "-q", "--cached", "-r", "src"], check=True)
    with pytest.raises(SystemExit, match="the crate `some_name` needs src/lib.rt, which would not be in the sdist"):
        backend.build_sdist(root / "dist")


def test_an_sdist_needs_everything_inside_the_project(project, tmp_path):
    manifest = '[crates.some_name]\npath = "."\ndeps = ["below"]\nkind = "pyext"\n[crates.below]\npath = "../below"\n'
    root = project("", **{"rattle.toml": manifest})
    with pytest.raises(SystemExit, match="the crate `below` needs ../below/src/lib.rt"):
        backend.build_sdist(root / "dist")
    (root / "rattle.toml").write_text(f'include = ["{ROOT}/rattle.toml"]\n[crates.some_name]\npath = "."\ndeps = ["pyttle"]\nkind = "pyext"\n')
    with pytest.raises(SystemExit, match="crates need no include"):
        backend.build_sdist(root / "dist")


def test_the_package_itself(tmp_path):
    """Everything that a build needs is in it, and its version is that of pyproject.toml."""
    assert tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"] == pyttle.__version__
    names = check_record(tmp_path / _self.build_wheel(tmp_path))
    assert f"pyttle-{pyttle.__version__}-py3-none-any.whl" in os.listdir(tmp_path)
    framework = {name.removeprefix("pyttle/framework/") for name in names if name.startswith("pyttle/framework/")}
    expected = {path for part in _self.CONTENTS for path in ([ROOT / part] if (ROOT / part).is_file() else (ROOT / part).rglob("*"))}
    assert framework == {path.relative_to(ROOT).as_posix() for path in expected if path.is_file() and "__pycache__" not in path.parts}
    assert {"pyttle/cli.py", "pyttle/template/src/lib.rt", "pyttle/template/gitignore"} <= set(names)
    # the sdist gives the same package: it has the repository's layout
    with tarfile.open(tmp_path / _self.build_sdist(tmp_path)) as sdist:
        sdist.extractall(tmp_path / "unpacked", filter="data")
    unpacked = next((tmp_path / "unpacked").iterdir())
    code = "import sys; sys.path.insert(0, 'python'); from pyttle import _self; print(_self.build_wheel('.'))"
    name = subprocess.run([sys.executable, "-c", code], cwd=unpacked, capture_output=True, text=True, check=True).stdout.strip()
    with zipfile.ZipFile(tmp_path / name) as one, zipfile.ZipFile(unpacked / name) as two:
        info = f"pyttle-{pyttle.__version__}.dist-info"
        headers = email.message_from_bytes(one.read(f"{info}/METADATA"))
        assert headers["License-Expression"] == "Apache-2.0"
        assert not any(item.startswith("Private ::") for item in headers.get_all("Classifier", []))
        for filename in ("LICENSE", "NOTICE"):
            assert filename in headers.get_all("License-File")
            assert one.read(f"{info}/licenses/{filename}") == (ROOT / filename).read_bytes()
        assert {n: one.read(n) for n in one.namelist()} == {n: two.read(n) for n in two.namelist()}


# ---- projects --------------------------------------------------------------------------------------------------------


def test_new(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["new", "some folder/My-Project"]) == 0
    root = tmp_path / "some folder" / "My-Project"
    files = sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())
    assert files == [".gitignore", "pyproject.toml", "rattle.toml", "src/lib.rt", "tests/test_my_project.py"]
    assert not [path for path in files if "starter" in (root / path).read_text()]
    text = tomllib.loads((root / "pyproject.toml").read_text())
    assert text["project"]["name"] == "My-Project" and text["tool"]["pyttle"] == {"crate": "my_project", "backend": "rustc"}
    assert text["build-system"] == {"requires": [f"pyttle @ {ROOT.as_uri()}"], "build-backend": "pyttle"}
    assert "name a URL that they can reach" in capsys.readouterr().out
    monkeypatch.chdir(root)
    found = backend.Project()
    assert (found.crate, found.module, found.backend, found.package) == ("my_project", "my_project", "rustc", None)
    for name, message in (("some folder", "is no name"), ("json", "is taken"), ("1st", "is no name"), ("class", "is no name"),
                          ("core", "is taken"), (str(root), "exists already")):
        with pytest.raises(SystemExit, match=message):
            cli.main(["new", name])


@pytest.mark.parametrize("origin, expected", [
    (None, None),
    ({"url": "https://example.org/x.git", "vcs_info": {"vcs": "git", "commit_id": "abc", "requested_revision": "main"}}, "git+https://example.org/x.git@abc"),
    ({"url": "file:///some%20folder/pyttle", "dir_info": {}}, "file:///some%20folder/pyttle"),
    ({"url": "file:///tmp/pyttle-0.1.0-py3-none-any.whl", "archive_info": {}}, "file:///tmp/pyttle-0.1.0-py3-none-any.whl"),
    ({"url": "https://example.org/pyttle-0.1.0.tar.gz", "archive_info": {}}, "https://example.org/pyttle-0.1.0.tar.gz"),
])
def test_a_new_project_gets_pyttle_from_where_this_one_came(monkeypatch, origin, expected):
    class Installed:
        def read_text(self, name):
            return json.dumps(origin) if origin else None

    monkeypatch.setattr(cli.importlib.metadata, "distribution", lambda name: Installed())
    assert cli.requirement() == (f"pyttle @ {expected}" if expected else f"pyttle=={pyttle.__version__}")


@pytest.mark.parametrize("tool, files, message", [
    ('crates = "x"', {}, "has the keys crate, backend and package"), ('crate = "gone"', {}, "no crate named `gone`"),
    ('backend = "llvm"', {}, "there is no backend `llvm`"), ('package = "gone"', {}, "is no folder inside the project"),
    ('package = "."', {}, "is no folder inside the project"), ('package = "a-b"', {"a-b/x": ""}, "is no name for one"),
    ("", {"rattle.toml": '[crates.x]\n'}, "0 extension crates"),
    ("", {"rattle.toml": '[crates.some_name]\npath = "."\ndeps = ["gone"]\nkind = "pyext"\n'}, "no crate named `gone`"),
])
def test_projects_that_are_refused(project, tool, files, message):
    root = project("", tool, **files)
    with pytest.raises(SystemExit, match=re.escape(message)):
        backend.build_wheel(root / "dist")


def test_the_manifest_needs_no_include_for_pyttle(project):
    """The crates come from beside the tools, unless a manifest has crates of these names."""
    root = project()
    crates = rattle_manifest.load(root)
    assert set(crates) == {"some_name", "pyttle", "pyttle_ffi"}
    assert crates["pyttle"]["path"] == str(ROOT / "crates" / "pyttle") and crates["pyttle"]["csrc"] == [str(ROOT / "crates/pyttle/csrc/pyshim.c")]
    (root / "theirs.toml").write_text('[crates.pyttle]\npath = "mine"\n')
    (root / "rattle.toml").write_text('include = ["theirs.toml"]\n' + (root / "rattle.toml").read_text())
    assert rattle_manifest.load(root)["pyttle"]["path"] == str(root / "mine")


def test_an_interpreter_without_a_stable_abi(project, tmp_path):
    project()
    python = tmp_path / "python3.14t"
    python.write_text(f"#!/bin/sh\necho '[[3, 14, 0], true, \"{tmp_path}\", \"3.14.0\"]'\n")
    python.chmod(0o755)
    with pytest.raises(BuildError, match="a free-threaded build before 3.15 has no stable ABI"):
        backend.Project().build(backend.Options(True, python=str(python)))


def test_a_folder_that_is_no_project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit, match="no pyproject.toml in .* `pyttle new NAME`"):
        cli.main(["build"])
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1"\n')
    with pytest.raises(SystemExit, match="there is no rattle.toml"):
        cli.main(["build"])


def test_what_the_machine_lacks(project, tmp_path_factory, monkeypatch):
    root = project()
    tools = tmp_path_factory.mktemp("bin")
    monkeypatch.setenv("PATH", str(tools))
    for missing, name in (("no `cc` on PATH: install a C compiler", "cc"), ("no `nm`", "nm"), ("no `readelf`", "readelf"),
                          ("no `cargo` on PATH: install Rust", "cargo"), ("no `rustc`", "rustc"), ("no `ar`", "ar")):
        with pytest.raises(SystemExit, match=missing):
            backend.build_wheel(root / "dist")
        (tools / name).write_text("#!/bin/sh\nexit 1\n")
        (tools / name).chmod(0o755)
    monkeypatch.setenv("RATTLE", str(tools / "rattle"))
    with pytest.raises(SystemExit, match="no Rattle compiler: name it with RATTLE"):
        backend.build_wheel(root / "dist", {"backend": "rattle"})
    headless = tools / "python3.12"
    headless.write_text(f"#!/bin/sh\necho '[[3, 12, 0], false, \"{tools}\", \"3.12.0\"]'\n")
    headless.chmod(0o755)
    with pytest.raises(SystemExit, match=r"python3.12 \(3.12.0\) has no Python.h in"):
        backend.build_wheel(root / "dist", {"headers": str(headless)})
    monkeypatch.setattr(backend.platform, "machine", lambda: "aarch64")
    with pytest.raises(SystemExit, match="Linux on x86-64 only"):
        backend.build_wheel(root / "dist")


def test_develop_needs_an_environment(project, monkeypatch, tmp_path):
    project()
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.setattr(sys, "prefix", sys.base_prefix)
    with pytest.raises(SystemExit, match="no virtual environment is active"):
        cli.main(["develop"])
    monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "gone"))
    with pytest.raises(SystemExit, match="which has no bin/python"):
        cli.main(["develop"])


def test_settings():
    options = backend.Options.of_settings({"abi": "abi3t", "release": "False", "backend": "rattle"}, release=True)
    assert (options.abi, options.release, options.backend, options.headers) == ("abi3t", False, "rattle", None)
    assert backend.Options.of_settings(None, release=False).release is False
    for settings, message in (({"abi": "cp313"}, "one of abi3, abi3t"), ({"release": "1"}, "true or false"),
                              ({"color": "red"}, "no setting `color`"), ({"abi": ["abi3", "abi3t"]}, "given once")):
        with pytest.raises(BuildError, match=message):
            backend.Options.of_settings(settings, release=True)


# ---- licenses --------------------------------------------------------------------------------------------------------


def test_notices_of_rattle(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    texts = ["LICENSE", "NOTICE", "rattle/LICENSE", "rattle/NOTICE", "rattle/library/std/third_party/a/LICENSE-MIT",
             "rattle/library/third_party/b/COPYING"]
    for name in (*texts, "rattle/MODULE.bazel", "rattle/library/third_party/go/copying.rt", "rattle/compiler/third_party/c/LICENSE",
                 "rattle/build/rattle"):
        (checkout / name).parent.mkdir(parents=True, exist_ok=True)
        (checkout / name).write_text(name)
    expected = {f"third-party/rattle/{name}" for name in texts} | {"third-party/pyttle/LICENSE", "third-party/pyttle/NOTICE"}
    # from the checkout around the compiler
    monkeypatch.setenv("RATTLE", str(checkout / "rattle" / "build" / "rattle"))
    monkeypatch.setenv("RATTLE_STD", str(tmp_path / "std"))
    found, missing = notices.collect("rattle", tmp_path)
    assert set(found) == expected and missing is None
    # from the folder that rattle-std.sh fills
    subprocess.run(["sh", ROOT / "tools" / "rattle-std.sh", "--licenses", checkout, tmp_path / "std"], check=True, capture_output=True)
    monkeypatch.setenv("RATTLE", "/gone/rattle")
    found, missing = notices.collect("rattle", tmp_path)
    assert set(found) == expected and missing is None
    # from nowhere
    shutil.rmtree(tmp_path / "std")
    found, missing = notices.collect("rattle", tmp_path)
    assert set(found) == {"third-party/pyttle/LICENSE", "third-party/pyttle/NOTICE"} and "rattle-std.sh --licenses" in missing


def test_notices_of_rust(tmp_path, monkeypatch):
    (tmp_path / "rustc").write_text(f"#!/bin/sh\necho {tmp_path}/sysroot\n")
    (tmp_path / "rustc").chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path), prepend=os.pathsep)
    found, missing = notices.collect("rustc", tmp_path)
    assert len(found) == 2 and "the notices of Rust's standard library" in missing
    folder = tmp_path / "sysroot" / "share" / "doc" / "rust"
    (folder / "licenses").mkdir(parents=True)
    (folder / "COPYRIGHT-library.html").write_text("License: MIT OR Apache-2.0")
    for name in ("MIT", "Apache-2.0", "GPL-2.0-only"):
        (folder / "licenses" / f"{name}.txt").write_text(name)
    found, missing = notices.collect("rustc", tmp_path)
    assert missing is None and {name.removeprefix("third-party/rust/") for name in found if "/rust/" in name} == {
        "COPYRIGHT-library.html", "licenses/MIT.txt", "licenses/Apache-2.0.txt"}
