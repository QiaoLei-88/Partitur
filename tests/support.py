"""Shared by the tests: installing Partitur's tools into a test's records
directory, and loading a tool's code as ptt loads its siblings.

Importing this module points the tools' bytecode cache (XDG_CACHE_HOME, see
project/bin/lib/partitur_loader.py) at a directory of this test run, removed
at exit, so that the tests never write the user's cache.
"""
import atexit
import os
import runpy
import shutil
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
PROJECT_BIN = HERE / "project" / "bin"

if "PARTITUR_TEST_CACHE" not in os.environ:
    os.environ["PARTITUR_TEST_CACHE"] = tempfile.mkdtemp(prefix="partitur-test-cache-")
    atexit.register(shutil.rmtree, os.environ["PARTITUR_TEST_CACHE"], True)
os.environ["XDG_CACHE_HOME"] = os.environ["PARTITUR_TEST_CACHE"]


def copy_tools(bin_dir, *names):
    """Copy the named launchers and the complete library shipped by install."""
    lib = bin_dir / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    for module in (PROJECT_BIN / "lib").glob("*.py"):
        shutil.copy(module, lib)
    for name in names:
        shutil.copy(PROJECT_BIN / name, bin_dir / name)


def load_tool(bin_dir, name):
    """The globals of the tool `name` installed in bin_dir, run afresh."""
    lib = bin_dir / "lib"
    return vars(runpy.run_path(str(lib / "partitur_loader.py"))["load"](name, str(lib)))
