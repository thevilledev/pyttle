"""The build backend of the package `pyttle` itself: this folder, with the framework's crates and tools as framework/."""

from pathlib import Path

from . import archive
from .framework import CONTENTS, ROOT, files_below
from .metadata import Metadata

PACKAGE = Path(__file__).resolve().parent


def contents():
    """The repository's files that the package holds: {path in the repository: file}."""
    paths = [path for name in CONTENTS for path in (files_below(ROOT / name) if (ROOT / name).is_dir() else [ROOT / name])]
    return {path.relative_to(ROOT).as_posix(): path for path in paths}


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    metadata = Metadata(ROOT)
    files = {f"pyttle/{path.relative_to(PACKAGE).as_posix()}": path for path in files_below(PACKAGE)}
    files |= {f"pyttle/framework/{name}": path for name, path in contents().items()}
    return archive.write_wheel(wheel_directory, metadata.stem, ("py3", "none", "any"), files, metadata.info())


def build_sdist(sdist_directory, config_settings=None):
    metadata = Metadata(ROOT)
    files = {path.relative_to(ROOT).as_posix(): path for path in [ROOT / "pyproject.toml", ROOT / "README.md",
                                                               ROOT / "python/README.md", *files_below(PACKAGE)]}
    return archive.write_sdist(sdist_directory, metadata.stem, {**files, **contents(), "PKG-INFO": metadata.text()})
