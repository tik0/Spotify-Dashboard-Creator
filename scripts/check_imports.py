"""Check module imports and the repository's narrow symbol exceptions."""

import ast
import importlib.machinery
import pathlib
import sys
import tokenize

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _is_module(name: str, search: list[str]) -> bool:
    locations = search
    for part in name.split("."):
        spec = importlib.machinery.PathFinder.find_spec(part, locations)
        if spec is None:
            return False
        locations = list(spec.submodule_search_locations or [])
    return True


def _type_only_imports(tree: ast.Module) -> set[ast.ImportFrom]:
    imports: set[ast.ImportFrom] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        condition = node.test
        if (
            isinstance(condition, ast.Name) and condition.id == "TYPE_CHECKING"
        ) or (
            isinstance(condition, ast.Attribute)
            and isinstance(condition.value, ast.Name)
            and condition.value.id == "typing"
            and condition.attr == "TYPE_CHECKING"
        ):
            for statement in node.body:
                imports.update(
                    child
                    for child in ast.walk(statement)
                    if isinstance(child, ast.ImportFrom)
                )
    return imports


def _allowed(
    node: ast.ImportFrom, name: str, path: pathlib.Path, type_only: bool
) -> bool:
    if name == "*":
        return False
    module = node.module or ""
    if not node.level:
        if module in {"typing", "collections.abc"}:
            return True
        if (module, name) in {
            ("__future__", "annotations"),
            ("loguru", "logger"),
        }:
            return True
        if module == "loguru" and name == "Record" and type_only:
            return True
        return _is_module(f"{module}.{name}", [str(_ROOT / "src"), *sys.path])
    parent = path.parent
    for _ in range(node.level - 1):
        parent = parent.parent
    return _is_module(f"{module}.{name}" if module else name, [str(parent)])


def main() -> int:
    """Return 1 for import violations, 2 for check errors, or 0 on success."""
    roots = [pathlib.Path(value) for value in sys.argv[1:]]
    if not roots:
        roots = [_ROOT / directory for directory in ("src", "tests", "scripts")]
    paths: set[pathlib.Path] = set()
    for root in roots:
        if root.is_dir():
            paths.update(root.rglob("*.py"))
        else:
            paths.add(root)
    violations = False
    for path in sorted(paths):
        try:
            with tokenize.open(path) as stream:
                tree = ast.parse(stream.read(), filename=str(path))
        except OSError, SyntaxError, UnicodeError:
            print(
                f"Could not parse Python file: {ascii(str(path))}",
                file=sys.stderr,
            )
            return 2
        type_only = _type_only_imports(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            for alias in node.names:
                if not _allowed(node, alias.name, path, node in type_only):
                    print(
                        f"{ascii(str(path))}:{node.lineno}: "
                        "Use a module import."
                    )
                    violations = True
    if violations:
        return 1
    print("Module-import check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
