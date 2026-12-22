"""Writes wheels and sdists. The same contents give the same bytes: entries are sorted, belong to nobody, and all have the
time $SOURCE_DATE_EPOCH, or else 1980, the oldest that a zip file can name.
"""

import base64
import gzip
import hashlib
import io
import os
import tarfile
import time
import zipfile
from pathlib import Path

OLDEST = 315532800  # 1980-01-01


def timestamp():
    return max(OLDEST, int(os.environ.get("SOURCE_DATE_EPOCH") or OLDEST))


def content(source):
    """(bytes, mode) of an entry, which is given as text, bytes or a file."""
    if isinstance(source, Path):
        return source.read_bytes(), 0o755 if os.access(source, os.X_OK) else 0o644
    return source.encode() if isinstance(source, str) else source, 0o644


def wheel_file(python, abi, platform):
    """The WHEEL file. A tag such as cp315-abi3.abi3t-linux_x86_64 stands for several, which are listed one by one."""
    from . import __version__

    tags = "".join(f"Tag: {p}-{a}-{t}\n" for p in python.split(".") for a in abi.split(".") for t in platform.split("."))
    pure = "true" if platform == "any" else "false"
    return f"Wheel-Version: 1.0\nGenerator: pyttle {__version__}\nRoot-Is-Purelib: {pure}\n{tags}"


def write_wheel(folder, stem, tag, files, info):
    """Writes FOLDER/STEM-PYTHON-ABI-PLATFORM.whl and returns its name. `files` go into site-packages, `info` into the
    folder STEM.dist-info; both are {path: text, bytes or file}. WHEEL and RECORD are added."""
    name = f"{stem}-{'-'.join(tag)}.whl"
    metadata = {f"{stem}.dist-info/{path}": source for path, source in {**info, "WHEEL": wheel_file(*tag)}.items()}
    record = f"{stem}.dist-info/RECORD"
    rows = []
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        def add(path, data, mode):
            entry = zipfile.ZipInfo(path, time.gmtime(timestamp())[:6])
            entry.compress_type, entry.create_system, entry.external_attr = zipfile.ZIP_DEFLATED, 3, (0o100000 | mode) << 16
            archive.writestr(entry, data)

        for path, source in [*sorted(files.items()), *sorted(metadata.items())]:  # dist-info last, as the format recommends
            data, mode = content(source)
            add(path, data, mode)
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
            quoted = '"' + path.replace('"', '""') + '"' if set(path) & set(',"') else path
            rows.append(f"{quoted},sha256={digest},{len(data)}\n")
        add(record, "".join(rows) + f"{record},,\n", 0o644)
    replace(Path(folder) / name, buffer.getvalue())
    return name


def write_sdist(folder, stem, files):
    """Writes FOLDER/STEM.tar.gz with every file below the folder STEM, and returns its name."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path, source in sorted(files.items()):
            data, mode = content(source)
            entry = tarfile.TarInfo(f"{stem}/{path}")
            entry.size, entry.mode, entry.mtime = len(data), mode, timestamp()
            archive.addfile(entry, io.BytesIO(data))
    replace(Path(folder) / f"{stem}.tar.gz", gzip.compress(buffer.getvalue(), mtime=timestamp()))
    return f"{stem}.tar.gz"


def replace(path, data, mode=0o644):
    """Puts a new file in the place of the old one. A process that has the old one mapped keeps it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    temporary.chmod(mode)
    os.replace(temporary, path)
