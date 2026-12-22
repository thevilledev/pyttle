"""The `[project]` table of pyproject.toml as core metadata: METADATA (or PKG-INFO) and entry_points.txt.

https://packaging.python.org/en/latest/specifications/pyproject-toml/ says what the table may hold. pyttle fills in nothing
but license files, so `dynamic` can name only those.
"""

import re
import tomllib
from email.headerregistry import Address
from pathlib import Path

from .framework import BuildError

TYPES = {"name": str, "version": str, "description": str, "readme": (str, dict), "requires-python": str, "license": (str, dict),
         "license-files": list, "authors": list, "maintainers": list, "keywords": list, "classifiers": list, "urls": dict,
         "scripts": dict, "gui-scripts": dict, "entry-points": dict, "dependencies": list, "optional-dependencies": dict,
         "import-names": list, "import-namespaces": list, "dynamic": list}
NAME = re.compile(r"[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?")
# PEP 440, normal form: versions that need no rewriting for the file's name
VERSION = re.compile(r"([1-9]\d*!)?(0|[1-9]\d*)(\.(0|[1-9]\d*))*((a|b|rc)(0|[1-9]\d*))?(\.post(0|[1-9]\d*))?(\.dev(0|[1-9]\d*))?"
                     r"(\+[a-z0-9]+(\.[a-z0-9]+)*)?", re.ASCII)
README_TYPES = {".md": "text/markdown", ".rst": "text/x-rst", ".txt": "text/plain"}
LICENSE_FILES = ["LICEN[CS]E*", "COPYING*", "NOTICE*", "AUTHORS*"]  # without a key `license-files`


def normalized(name):
    return re.sub(r"[-_.]+", "-", name).lower()


class Metadata:
    def __init__(self, root):
        self.root = Path(root)
        self.path = self.root / "pyproject.toml"
        try:
            self.document = tomllib.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise BuildError(f"cannot read {self.path}: {error}")
        self.table = self.document.get("project")
        if not isinstance(self.table, dict):
            raise BuildError(f"{self.path} has no table [project]")
        self.check()
        self.name, self.version = self.table["name"], self.table["version"]
        self.stem = f"{normalized(self.name).replace('-', '_')}-{self.version}"
        self.dependencies = self.table.get("dependencies", [])
        self.license_files = self.own_license_files()

    def fail(self, text):
        raise BuildError(f"{self.path}: {text}")

    def check(self):
        table = self.table
        for key, value in table.items():
            if key not in TYPES:
                self.fail(f"[project] has no key `{key}`")
            if not isinstance(value, TYPES[key]):
                self.fail(f"`{key}` has the wrong type ({type(value).__name__})")
            if isinstance(value, list) and key not in ("authors", "maintainers") and not all(isinstance(item, str) for item in value):
                self.fail(f"`{key}` must be a list of strings")
        for key in table.get("dynamic", []):
            if key != "license-files":
                self.fail(f"`{key}` is dynamic, but pyttle has no way to find it: write it down in [project]")
        if not NAME.fullmatch(table.get("name", "")):
            self.fail("[project] needs a `name` of letters, digits, `-`, `_` and `.`")
        if not VERSION.fullmatch(table.get("version", "")):
            self.fail("[project] needs a `version` in its normal form, such as 1.0, 1.2.3rc1 or 2.0.dev4")
        if "\n" in table.get("description", ""):
            self.fail("`description` must be one line; longer text goes into the readme")
        if {"console_scripts", "gui_scripts"} & set(table.get("entry-points", {})):
            self.fail("console_scripts and gui_scripts are the tables [project.scripts] and [project.gui-scripts]")
        if set(table.get("import-names", [])) & set(table.get("import-namespaces", [])):
            self.fail("`import-names` and `import-namespaces` name the same module")

    def file(self, name, what):
        path = self.root / name
        if not path.resolve().is_relative_to(self.root.resolve()):
            self.fail(f"the {what} {name} is outside the project")
        if not path.is_file():
            self.fail(f"the {what} {name} does not exist")
        return path

    def text_or_file(self, key):
        """The text of a table with `text` or `file`."""
        value = self.table[key]
        if ("text" in value) == ("file" in value):
            self.fail(f"`{key}` needs either `text` or `file`")
        return value["text"] if "text" in value else self.file(value["file"], key).read_text(encoding="utf-8")

    def readme(self):
        """(content type, text)."""
        value = self.table["readme"]
        if isinstance(value, dict):
            if "content-type" not in value:
                self.fail("the table `readme` needs a `content-type`")
            return value["content-type"], self.text_or_file("readme")
        kind = README_TYPES.get(Path(value).suffix.lower())
        if kind is None:
            self.fail(f"the readme {value} is neither .md, .rst nor .txt: write readme = {{ file = \"{value}\", content-type = .. }}")
        return kind, self.file(value, "readme").read_text(encoding="utf-8")

    def own_license_files(self):
        """The project's license files as paths below its folder."""
        found = set()
        for pattern in self.table.get("license-files", LICENSE_FILES):
            if ".." in Path(pattern).parts or Path(pattern).is_absolute():
                self.fail(f"license-files: `{pattern}` leads out of the project")
            matches = {path.relative_to(self.root).as_posix() for path in self.root.glob(pattern) if path.is_file()}
            if not matches and "license-files" in self.table:
                self.fail(f"license-files: nothing matches `{pattern}`")
            found |= matches
        return sorted(found)

    def text(self, further_licenses=(), dynamic=()):
        """METADATA. `further_licenses` are what a wheel has besides the project's own. They are listed if the project leaves
        license files to its build backend: it has no key `license-files`, or names it in `dynamic`."""
        table = self.table
        newer = "import-names" in table or "import-namespaces" in table
        fields = [("Metadata-Version", "2.5" if newer else "2.4"), ("Name", self.name), ("Version", self.version)]
        fields += [("Dynamic", field) for field in dynamic]
        add = lambda field, value: fields.append((field, value))
        if "description" in table:
            add("Summary", table["description"])
        if table.get("keywords"):
            add("Keywords", ",".join(table["keywords"]))
        for key, field in (("authors", "Author"), ("maintainers", "Maintainer")):
            self.add_people(add, key, field)
        license = table.get("license")
        if isinstance(license, str):
            add("License-Expression", license)
        elif license is not None:
            add("License", self.text_or_file("license").strip().replace("\n", "\n        "))
        listed = further_licenses if "license-files" not in table or "license-files" in table.get("dynamic", []) else ()
        for path in [*self.license_files, *listed]:
            add("License-File", path)
        for item in table.get("classifiers", []):
            add("Classifier", item)
        for label, url in table.get("urls", {}).items():
            add("Project-URL", f"{label}, {url}")
        if "requires-python" in table:
            add("Requires-Python", table["requires-python"])
        for item in self.dependencies:
            add("Requires-Dist", item)
        for extra, items in table.get("optional-dependencies", {}).items():
            extra = normalized(extra)
            add("Provides-Extra", extra)
            for item in items:
                add("Requires-Dist", with_extra(item, extra))
        for key, field in (("import-names", "Import-Name"), ("import-namespaces", "Import-Namespace")):
            for name in table.get(key, []) or [""] * (key in table):
                add(field, name)
        kind, body = self.readme() if "readme" in table else (None, "")
        if kind:
            add("Description-Content-Type", kind)
        for field, value in fields:
            if "\n" in value and field != "License":
                self.fail(f"{field} must be one line")
        return "".join(f"{field}: {value}\n" for field, value in fields) + (f"\n{body}" if body else "")

    def add_people(self, add, key, field):
        names, mails = [], []
        for person in self.table.get(key, []):
            if not isinstance(person, dict) or not person or set(person) - {"name", "email"}:
                self.fail(f"each of `{key}` is a table with a `name`, an `email` or both")
            name = person.get("name", "")
            if "," in name:
                self.fail(f"`{key}`: a name must not contain a comma")
            if "email" in person:
                try:
                    mails.append(str(Address(name, addr_spec=person["email"])))
                except Exception:
                    self.fail(f"`{key}`: {person['email']} is not an e-mail address")
            else:
                names.append(name)
        if names:
            add(field, ", ".join(names))
        if mails:
            add(f"{field}-email", ", ".join(mails))

    def entry_points(self):
        groups = {"console_scripts": self.table.get("scripts", {}), "gui_scripts": self.table.get("gui-scripts", {}),
                  **self.table.get("entry-points", {})}
        return "\n".join(f"[{group}]\n" + "".join(f"{name} = {value}\n" for name, value in entries.items())
                         for group, entries in groups.items() if entries)

    def info(self, notices=None):
        """The dist-info files of a wheel, without those about the archive itself. `notices` are license texts of others:
        {path: text or file}."""
        notices = notices or {}
        files = {"METADATA": self.text(sorted(notices)), "entry_points.txt": self.entry_points()}
        if not files["entry_points.txt"]:
            del files["entry_points.txt"]
        files |= {f"licenses/{path}": self.root / path for path in self.license_files}
        return files | {f"licenses/{path}": source for path, source in notices.items()}


def with_extra(requirement, extra):
    """The requirement, asked for only with the extra."""
    # In `name @ URL ; marker` the URL may have a semicolon of its own, so a space has to come before the marker's.
    parts = re.split(r"\s+;" if re.match(r"[^;]*@", requirement) else r"\s*;", requirement, maxsplit=1)
    marker = f"({parts[1].strip()}) and " if len(parts) == 2 else ""
    return f"{parts[0].strip()}{' ' if '@' in parts[0] else ''}; {marker}extra == '{extra}'"
