"""The package's import graph stays acyclic, including imports made inside functions.

A cycle hidden in a function-level import works until someone moves the import to the top
of the module; the model modules (separation, guitar, vocals, lyrics) must not reach back
into the analysis engine that loads them.
"""

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "otoutsushi"


def imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level == 1 and node.module:
            names.add(node.module.split(".")[0])
        elif node.level == 1:
            names.update(alias.name for alias in node.names)
        elif node.module and node.module.startswith("otoutsushi."):
            names.add(node.module.split(".")[1])
    return {name for name in names if (PACKAGE / f"{name}.py").is_file()} - {path.stem}


def graph() -> dict[str, set[str]]:
    return {path.stem: imports(path) for path in PACKAGE.glob("*.py")}


def test_package_imports_have_no_cycle():
    edges = graph()
    done: set[str] = set()

    def visit(module: str, trail: list[str]):
        if module in trail:
            cycle = trail[trail.index(module) :] + [module]
            raise AssertionError("import cycle: " + " -> ".join(cycle))
        if module in done:
            return
        for target in sorted(edges[module]):
            visit(target, trail + [module])
        done.add(module)

    for module in sorted(edges):
        visit(module, [])


def test_model_modules_do_not_import_the_engine():
    edges = graph()
    for module in ("guitar", "roformer", "harmony", "lyrics", "weights"):
        assert "engine" not in edges[module], module


def test_the_graph_sees_function_level_imports():
    # guitar imports its weights' download inside a function.
    assert "weights" in graph()["guitar"]
