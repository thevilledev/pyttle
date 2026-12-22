"""Builds and packages Python extension modules written with pyttle.

The command is in cli.py. As a build backend (`build-backend = "pyttle"` in a project's pyproject.toml), this module has
the hooks of PEP 517 and PEP 660.
"""

__version__ = "0.1.0"

from .backend import (build_editable, build_sdist, build_wheel, prepare_metadata_for_build_wheel)  # noqa: E402

__all__ = ["build_editable", "build_sdist", "build_wheel", "prepare_metadata_for_build_wheel"]
