"""The two flavors of a pyttle extension: which interpreters load it, how it is compiled, and where its files go. Shared by
pyext.py, shadow.py and rattle-build.

    abi3    CPython 3.11 and later, regular builds       MODULE.abi3.so
    abi3t   CPython 3.15 and later, free-threaded builds and regular ones       MODULE.abi3t.so

Both come from the same sources. Under abi3t every crate has the feature `abi3t` (`#[cfg(feature = "abi3t")]`, which
Rattle reads in `.rs` files only), and C files are compiled with Py_TARGET_ABI3T.
"""

import json
import os
import subprocess
from pathlib import Path


class Flavor:
    def __init__(self, name, oldest, defines, free_threaded):
        self.name, self.oldest, self.defines, self.free_threaded = name, oldest, defines, free_threaded
        self.suffix = f".{name}.so"
        # the files of abi3 keep the places they have always had
        self.default = name == "abi3"

    def __repr__(self):
        return self.name

    def beside(self, folder):
        """The folder of this flavor's version of `folder`: itself for abi3, else FOLDER-NAME."""
        folder = Path(folder)
        return folder if self.default else folder.with_name(f"{folder.name}-{self.name}")

    def below(self, folder):
        """As `beside`, for a folder that the user chose (an environment variable): FOLDER/NAME, so inside it."""
        return Path(folder) if self.default else Path(folder) / self.name


ABI3 = Flavor("abi3", (3, 11), [], False)
ABI3T = Flavor("abi3t", (3, 15), ["-DPy_TARGET_ABI3T=0x030F0000"], True)
FLAVORS = {flavor.name: flavor for flavor in (ABI3, ABI3T)}


class Interpreter:
    """What the tools need to know of a Python, asked from the executable itself."""

    ASK = ("import json, sys, sysconfig; print(json.dumps([sys.version_info[:3], bool(sysconfig.get_config_var('Py_GIL_DISABLED')), "
           "sysconfig.get_paths()['include'], sys.version.split()[0]]))")
    known = {}

    def __init__(self, path):
        self.path = str(path)
        asked = subprocess.run([self.path, "-I", "-c", self.ASK], capture_output=True, text=True, env=dict(os.environ))
        if asked.returncode != 0:
            raise OSError(f"{path} does not run: {asked.stderr.strip()}")
        version, self.free_threaded, include, self.version_text = json.loads(asked.stdout)
        self.version, self.include = tuple(version), Path(include)

    @classmethod
    def of(cls, path):
        if str(path) not in cls.known:
            cls.known[str(path)] = cls(path)
        return cls.known[str(path)]

    def __str__(self):
        return f"{self.path} ({self.version_text}{'t' if self.free_threaded else ''})"

    def has_headers(self):
        return (self.include / "Python.h").is_file()

    def flavor(self):
        """The one that is made for it."""
        return ABI3T if self.free_threaded else ABI3

    def loads(self, flavor):
        """Whether it can run modules of this flavor."""
        return self.version[:2] >= flavor.oldest and (flavor.free_threaded or not self.free_threaded)

    def compiles(self, flavor):
        """Whether its headers can be used for this flavor: those of a free-threaded build know no abi3."""
        return self.loads(flavor) and self.has_headers()
