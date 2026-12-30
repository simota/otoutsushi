"""The app and its worker agree on the operations the app can ask for.

The app sends each request as {"command": name, ...} (src/bridge.ts `rpc`); the worker
answers in `worker.handle`. A name sent by the app that the worker does not handle only
fails when a user reaches that button ("不明な操作です"), so the two lists are compared
here from the source.
"""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def handled() -> set[str]:
    """The command names `worker.handle` compares the request's command with."""
    tree = ast.parse((ROOT / "otoutsushi/worker.py").read_text(encoding="utf-8"))
    handle = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "handle"
    )
    names = set()
    for node in ast.walk(handle):
        if not (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == "command"
        ):
            continue
        for op, right in zip(node.ops, node.comparators):
            if isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(right, ast.Constant):
                names.add(right.value)
            elif isinstance(op, ast.In) and isinstance(right, (ast.Set, ast.Tuple, ast.List)):
                names.update(e.value for e in right.elts if isinstance(e, ast.Constant))
    return names


def sent() -> set[str]:
    """Command names written in the app's source: `command: "x"`, and the model
    setups App chooses by name ({separation: "setup", lyrics: "lyrics_setup", ...})."""
    names = set()
    for path in (ROOT / "src").glob("*.ts*"):
        if ".test." in path.name:
            continue
        text = path.read_text(encoding="utf-8")
        names.update(re.findall(r'\bcommand: "([a-z_]+)"', text))
        names.update(re.findall(r':\s*"((?:[a-z]+_)?setup)",', text))
    return names


def test_every_command_the_app_sends_is_handled():
    assert sent() - handled() == set()


def test_the_scan_sees_both_sides():
    # Guards the regular expressions and the AST walk above against finding nothing.
    app, worker = sent(), handled()
    for name in ("status", "load", "save", "analyze", "setup", "guitar_setup", "export_mix"):
        assert name in app, name
        assert name in worker, name
