"""Loads the code of Partitur's commands (ptt, pr, test-run) with a bytecode cache.

Each command in bin/ is a small script; its code is bin/lib/<command>.py,
loaded here. Python never caches a script it runs directly, so
compiling the commands' code would be paid on every call.

The cache is outside every repository: $XDG_CACHE_HOME/partitur/bytecode/ (an
absolute XDG_CACHE_HOME), else ~/.cache/partitur/bytecode/. A cache file is
named by the module, a hash of its source, and the Python implementation
(`ptt-<hash>.cpython-312.pyc`), so every copy of the same code shares one file;
changed code gets a new file. Nothing is written when Python is told not to
write bytecode (-B, PYTHONDONTWRITEBYTECODE). A missing, unreadable, or
mismatching cache file is compiled anew; an unwritable cache directory only
costs the compilation. Deleting the directory is always safe.
"""
import _imp
import importlib.util
import marshal
import os
import sys


def cache_dir():
    """The bytecode cache directory, or None if there is no home to put it in."""
    base = os.environ.get("XDG_CACHE_HOME", "")
    if not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".cache")
    if not os.path.isabs(base):
        return None
    return os.path.join(base, "partitur", "bytecode")


def code(path):
    """The compiled code of the Python file `path`, from the cache when it
    holds it; the cache file is named after the file."""
    name = os.path.basename(path)[:-len(".py")]
    with open(path, "rb") as f:
        source = f.read()
    directory = cache_dir()
    cache = None
    if directory:
        key = importlib.util.source_hash(source).hex()
        cache = os.path.join(directory, f"{name}-{key}.{sys.implementation.cache_tag}.pyc")
        try:
            with open(cache, "rb") as f:
                data = f.read()
            if data[:len(importlib.util.MAGIC_NUMBER)] == importlib.util.MAGIC_NUMBER:
                cached = marshal.loads(data[len(importlib.util.MAGIC_NUMBER):])
                # The file was compiled from some copy of this source; name
                # this copy in tracebacks, as Python's own import does.
                _imp._fix_co_filename(cached, path)
                return cached
        except (OSError, EOFError, ValueError, TypeError):
            pass
    compiled = compile(source, path, "exec", dont_inherit=True)
    if cache and not sys.flags.dont_write_bytecode:
        tmp = f"{cache}.{os.getpid()}.tmp"
        try:
            os.makedirs(directory, exist_ok=True)
            with open(tmp, "wb") as f:
                f.write(importlib.util.MAGIC_NUMBER + marshal.dumps(compiled))
            os.replace(tmp, cache)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
    return compiled


def load(name, lib, run_name=None):
    """Execute `lib`/<name>.py as a fresh module and return it. With run_name
    "__main__", it runs as the program (its `if __name__ == "__main__"` part)."""
    path = os.path.join(lib, f"{name}.py")
    module = type(sys)(run_name or f"partitur_{name.replace('-', '_')}")
    module.__file__ = path
    sys.modules[module.__name__] = module
    exec(code(path), module.__dict__)
    return module
