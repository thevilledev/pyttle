"""The pytest plugin of `tools/pyext.py test`: what every extension suite needs, in whatever workspace it is."""

import faulthandler
import os
import signal
import sys


def pytest_configure(config):
    """A Rattle panic is SIGILL, which pytest's faulthandler reports; a Rattle stack overflow is SIGTRAP, which
    faulthandler does not watch by default. chain=True lets the signal kill the process after the traceback, so
    that tools/pyext.py still sees the status. Registered here, not at import: while plugins are imported pytest
    captures fd 2, and the traceback would go to the capture file of a process that is about to die."""
    if hasattr(signal, "SIGTRAP"):
        faulthandler.register(signal.SIGTRAP, file=os.dup(sys.stderr.fileno()), chain=True)


def pytest_report_header(config):
    backend, checked = os.environ.get("PYEXT_BACKEND", "shadow"), os.environ.get("PYTTLE_CHECKED", "")
    gil = "" if getattr(sys, "_is_gil_enabled", lambda: True)() else ", no GIL"
    return (f"pyext backend: {backend}, {os.environ.get('PYEXT_ABI', 'abi3')}; PYTTLE_CHECKED={checked or 'unset'}; "
            f"python {sys.version.split()[0]}{gil}")
