"""The compatibility tags of a wheel: PYTHON-ABI-PLATFORM.

PYTHON-ABI follows from the flavor (tools/flavors.py):

    abi3    cp311-abi3           regular builds of CPython 3.11 and later
    abi3t   cp315-abi3.abi3t     CPython 3.15 and later, regular builds (abi3) and free-threaded ones (abi3t): the tag that
                                 PEP 803 gives files like these, which are compiled for both ABIs at once

PLATFORM is a promise (PEP 600): manylinux_2_N_x86_64 runs on every x86-64 Linux with glibc 2.N or later. It is read off
the file that was built, from the symbol versions and libraries it needs. A file that cannot keep the promise gets
linux_x86_64, which promises nothing, and which PyPI does not take.
"""

import os
import re
import subprocess

from .framework import BuildError

ABI_TAGS = {"abi3": ("cp311", "abi3"), "abi3t": ("cp315", "abi3.abi3t")}
# The oldest glibc that Rust's target x86_64-unknown-linux-gnu supports, whatever symbols a file needs.
OLDEST_GLIBC = 17
# Of the libraries that the manylinux policies expect on every system, those that a compiler may link by itself.
LIBRARIES = {"libc.so.6", "libm.so.6", "libdl.so.2", "libpthread.so.0", "librt.so.1", "libutil.so.1", "libgcc_s.so.1",
             "ld-linux-x86-64.so.2"}
NEWEST_LIBGCC = (4, 8, 0)  # the version of manylinux_2_17
RELATIVE_RELOCATIONS = "GLIBC_ABI_DT_RELR"  # the one version of glibc that is no number; it came with 2.36
PLAIN = "linux_x86_64"


def platform_tag(path, backend):
    """(tag, why it is not a manylinux tag or None, the glibc 2.N that the file needs or None)."""
    dump = subprocess.run(["readelf", "-W", "--dynamic", "--version-info", "--notes", path], capture_output=True, text=True,
                          env=dict(os.environ, LC_ALL="C"))
    if dump.returncode != 0:
        raise BuildError(f"readelf failed on {path}: {dump.stderr.strip()}")
    return judge(dump.stdout, backend)


def judge(dump, backend):
    """`platform_tag`, from the output of readelf."""
    libraries = set(re.findall(r"\(NEEDED\).*\[(.+)\]", dump))
    needed = re.search(r"^Version needs section.*?(?:\n\n|\Z)", dump, re.S | re.M)
    versions = set(re.findall(r"\bName: (\S+)", needed[0])) if needed else set()
    glibc, problem = [OLDEST_GLIBC], None
    for version in sorted(versions):
        library, _, number = version.partition("_")
        numbers = tuple(int(part) for part in number.split(".")) if re.fullmatch(r"\d+(\.\d+)*", number) else None
        if library == "GLIBC" and numbers and numbers[0] == 2:
            glibc.append(numbers[1])
        elif version == RELATIVE_RELOCATIONS:
            glibc.append(36)
        elif not (library == "GCC" and numbers and numbers <= NEWEST_LIBGCC):
            problem = f"it needs the symbol version {version}"
    if "libc.so.6" not in libraries:
        return PLAIN, "it is not linked against glibc", None
    if libraries - LIBRARIES:
        problem = f"it needs {', '.join(sorted(libraries - LIBRARIES))}"
    processor = re.search(r"x86 ISA needed:.*(x86-64-v[2-9])", dump)
    if processor or backend == "rattle":
        # Rattle's machine code is made for this processor, and carries no note about it.
        problem = f"its code needs a processor of the level {processor[1] if processor else 'x86-64-v3'} (AVX2)"
    minor = max(glibc)
    return (PLAIN if problem else f"manylinux_2_{minor}_x86_64"), problem, minor
