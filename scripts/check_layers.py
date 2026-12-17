"""Static import checks for the application layers."""

import ast
import sys
import tokenize
from collections.abc import Iterator
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

INFRA_STDLIB = {"sqlite3", "shelve", "subprocess", "http", "urllib", "socket", "smtplib"}


def under(module: str, prefix: str) -> bool:
    """Match a package or one of its submodules."""
    return module == prefix or module.startswith(prefix + ".")


def violation(source: str, target: str) -> bool:
    """Enforce core isolation and the direction of adapter dependencies."""
    top = target.split(".")[0]
    for layer in ("app.domain", "app.application"):
        if under(source, layer):
            if under(target, "app.domain") or under(target, layer):
                return False
            return top not in sys.stdlib_module_names or top in INFRA_STDLIB
    if under(source, "app.presentation"):
        if top in {"sqlite3", "pypdf", "docling", "httpx", "subprocess", "sqlalchemy"}:
            return True
        return under(target, "app") and not any(
            under(target, p) for p in ("app.domain", "app.application", "app.presentation")
        )
    if under(source, "app.infrastructure") and (
        under(target, "app.presentation") or under(target, "app.bootstrap")
    ):
        return True
    return under(source, "app.infrastructure") and under(target, "app.main")


def module_files(root: Path) -> dict[str, Path]:
    """Collect modules including package initializers."""
    result = {}
    for folder in ("app", "scripts"):
        for path in sorted((root / folder).rglob("*.py")):
            parts = path.relative_to(root).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            result[".".join(parts)] = path
    return result


def imports(module: str, path: Path, known: set[str]) -> Iterator[tuple[str, int]]:
    """Read absolute, relative, conditional and local static imports."""
    package = module if path.name == "__init__.py" else module.rpartition(".")[0]
    with tokenize.open(path) as stream:
        tree = ast.parse(stream.read(), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            parent = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                child = f"{parent}.{alias.name}"
                yield child if child in known else parent, node.lineno


def check(root: Path) -> None:
    """Reject cycles or imports crossing the allowed layer boundaries."""
    files = module_files(root)
    known = set(files)
    graph: dict[str, set[str]] = {s: set() for s in files}
    for source, path in files.items():
        for target, line in imports(source, path, known):
            if target in known and target != source:
                graph[source].add(target)
            if violation(source, target):
                raise AssertionError(f"{path}:{line} {source} -> {target}")
    tuple(TopologicalSorter(graph).static_order())


if __name__ == "__main__":
    check(Path.cwd())
