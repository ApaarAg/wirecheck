"""The names of standard-library modules, read without importing them."""

import importlib
import sys

import pytest

from wirecheck import stdlib
from wirecheck.stdlib import module_names


@pytest.mark.parametrize(
    "module",
    ["argparse", "asyncio.events", "collections", "contextlib", "dataclasses", "functools", "heapq", "json", "random"],
)
def test_every_public_name_of_a_module_is_found(module):
    assert {n for n in dir(importlib.import_module(module)) if not n.startswith("_")} <= module_names(module)


@pytest.mark.parametrize(
    "module",
    [
        "math",  # written in C
        "os",  # takes its names from a C module
        "signal",  # an enum writes its members into the module
        "concurrent.futures",  # has a module `__getattr__`
        "numpy",
        "no_such_module",
    ],
)
def test_a_module_that_cannot_be_known(module):
    assert module_names(module) is None


def test_modules_are_read_and_not_imported():
    # Importing these opens a browser and prints a poem.
    for name in ("antigravity", "this"):
        sys.modules.pop(name, None)
        assert module_names(name)
        assert name not in sys.modules


@pytest.fixture
def library(tmp_path, monkeypatch):
    """A standard library with one package `zoo` whose `__init__.py` the test writes."""
    monkeypatch.setattr(stdlib.sysconfig, "get_path", lambda name: str(tmp_path))
    monkeypatch.setattr(stdlib.sys, "stdlib_module_names", {"zoo", "_czoo"})
    (tmp_path / "zoo").mkdir()
    (tmp_path / "zoo" / "ape.py").write_text("def climb(): ...\n")

    def write(code):
        module_names.cache_clear()
        (tmp_path / "zoo" / "__init__.py").write_text(code)
        return module_names("zoo")

    yield write
    module_names.cache_clear()


@pytest.mark.parametrize(
    "code",
    [
        "lion = 1\n",
        "lion, bear = 1, 2\n",
        "import lion\n",
        "from _czoo import tiger as lion\n",
        "from .ape import climb as lion\n",
        "try:\n    from _czoo import lion\nexcept ImportError:\n    pass\n",
        "if 0:\n    def lion(): ...\n",
        "for lion in ():\n    pass\n",
        "def feed():\n    global lion\n    lion = 1\n",
        "try:\n    from _czoo import *\nexcept ImportError:\n    pass\nlion = 1\n",
    ],
)
def test_every_way_to_bind_a_name(library, code):
    assert {"lion", "ape"} <= library(code)


def test_names_inside_functions_and_star_imports(library):
    names = library("from .ape import *\n\n\ndef feed():\n    meat = 1\n")
    assert {"climb", "feed"} <= names
    assert "meat" not in names


@pytest.mark.parametrize(
    "code",
    [
        "from _czoo import *\n",
        "globals().update(lion=1)\n",
        "def add(name):\n    globals()[name] = 1\n",
        "def __getattr__(name): ...\n",
        "exec('lion = 1')\n",
        "import sys\nsys.modules[__name__] = 1\n",
        "def broken(:\n",
    ],
)
def test_a_module_that_changes_its_own_names_is_unknown(library, code):
    assert library(code) is None
