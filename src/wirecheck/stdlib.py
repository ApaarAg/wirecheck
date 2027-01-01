"""The names a standard-library module defines, read from its source file.

Nothing is imported: some modules do things when they are imported (`antigravity` opens a browser, `this` prints).
"""

from __future__ import annotations

import ast
import sys
import sysconfig
from collections.abc import Iterator
from functools import cache
from pathlib import Path

from .pyfacts import dotted as _dotted

# Calls that can add names which no statement shows.
_ADDS_NAMES = {"globals", "locals", "vars", "exec", "eval", "setattr"}


@cache
def module_names(dotted: str) -> frozenset[str] | None:
    """Every name that `from dotted import name` may give on some system, or None when it cannot be known.

    None for a module without a Python source file, one with a module `__getattr__`, and one that
    changes its own namespace while it runs.
    """
    return _names(dotted, frozenset())


def _names(dotted: str, seen: frozenset[str]) -> frozenset[str] | None:
    path = _source(dotted)
    if path is None or dotted in seen:
        return None
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError):
        return None
    names = {"__name__", "__doc__", "__file__", "__spec__", "__loader__", "__package__", "__builtins__", "__cached__"}
    if path.name == "__init__.py":
        names |= {"__path__"} | {entry.name.split(".")[0] for entry in path.parent.iterdir()}
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            names.update(node.names)
        elif _writes_globals(node):
            return None
    accelerators = _accelerators(tree)
    for node in _own_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name == "__getattr__":
                return None
            names.add(node.name)
        elif isinstance(node, ast.Attribute) and node.attr in ("_convert_", "global_enum"):
            return None  # `IntEnum._convert_("Signals", __name__, ...)` writes the members into the module
        elif isinstance(node, ast.Name):
            if node.id in _ADDS_NAMES or node.id == "global_enum":
                return None
            if isinstance(node.ctx, ast.Store):
                names.add(node.id)
        elif isinstance(node, ast.Subscript) and ast.unparse(node).endswith("sys.modules[__name__]"):
            return None  # the module replaces itself
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.Import):
            names.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    names.add(alias.asname or alias.name)
                    continue
                source = _absolute(dotted, path, node)
                more = _names(source, seen | {dotted})
                if more is not None:
                    names |= more
                elif node not in accelerators:
                    return None
    return frozenset(names)


def _writes_globals(node: ast.AST) -> bool:
    """`globals()[name] = ...` or `globals().update(...)`, also inside a function."""
    if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
        return False
    return (
        isinstance(node, (ast.Subscript, ast.Attribute))
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Name)
        and node.value.func.id == "globals"
    )


def _accelerators(tree: ast.Module) -> set[ast.AST]:
    """Star imports such as `try: from _heapq import *` / `except ImportError: pass`.

    The C module only replaces functions that the Python file defines too.
    """
    out: set[ast.AST] = set()
    for node in tree.body:
        if isinstance(node, ast.Try) and any(_dotted(h.type) == "ImportError" for h in node.handlers if h.type):
            out.update(stmt for stmt in node.body if isinstance(stmt, ast.ImportFrom))
    return out


def _own_nodes(tree: ast.Module) -> Iterator[ast.AST]:
    """Every node that runs when the module is imported, without the bodies of functions and classes."""
    todo: list[ast.AST] = list(tree.body)
    while todo:
        node = todo.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            todo += node.decorator_list
        elif not isinstance(node, ast.Lambda):
            todo += ast.iter_child_nodes(node)


def _absolute(dotted: str, path: Path, node: ast.ImportFrom) -> str:
    """The module that `from .events import *` in `dotted` names."""
    if not node.level:
        return node.module or ""
    parts = dotted.split(".")
    up = node.level - (path.name == "__init__.py")
    return ".".join([*parts[: len(parts) - up], *([node.module] if node.module else [])])


def _source(dotted: str) -> Path | None:
    parts = dotted.split(".")
    if parts[0] not in sys.stdlib_module_names:
        return None
    base = Path(sysconfig.get_path("stdlib")).joinpath(*parts)
    return next((p for p in (base / "__init__.py", base.with_name(base.name + ".py")) if p.is_file()), None)
