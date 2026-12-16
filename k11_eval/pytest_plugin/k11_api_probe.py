"""Report imports, module attributes and keyword arguments that do not exist in this environment.

Runs inside the locked-down test container (the collector's --api-checks), with the repository at /case.
Usage: python k11_api_probe.py PATH... (paths relative to the current directory). Prints JSON:
{"findings": [{"path", "line", "kind", "name"}]}, where kind is missing-module, missing-name,
missing-attribute or unexpected-keyword. Imports guarded by try/except ImportError, imports under
`if TYPE_CHECKING:` and modules that exist but fail to import are skipped rather than reported.
"""

import ast
import importlib
import importlib.util
import inspect
import json
import sys


GUARDS = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}


def guarded(handlers):
    for handler in handlers:
        names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        if handler.type is None or any(isinstance(n, ast.Name) and n.id in GUARDS for n in names):
            return True
    return False


def unguarded_imports(tree):
    """Yield import nodes that are not inside try/except ImportError or if TYPE_CHECKING."""
    def visit(node, skip):
        if isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            skip_body = skip or guarded(node.handlers)
            for child in node.body:
                yield from visit(child, skip_body)
            for child in [*node.handlers, *node.orelse, *node.finalbody]:
                yield from visit(child, skip)
            return
        if isinstance(node, ast.If):
            test = node.test
            name = test.id if isinstance(test, ast.Name) else test.attr if isinstance(test, ast.Attribute) else ""
            if name == "TYPE_CHECKING":
                for child in node.orelse:
                    yield from visit(child, skip)
                return
        if isinstance(node, (ast.Import, ast.ImportFrom)) and not skip:
            yield node
        for child in ast.iter_child_nodes(node):
            yield from visit(child, skip)
    yield from visit(tree, False)


def find_spec(name):
    try:
        return importlib.util.find_spec(name)
    except (ImportError, ValueError, AttributeError):
        return None


def load(name):
    """Import a module that exists; None if it exists but cannot be imported (not a hallucination)."""
    try:
        return importlib.import_module(name)
    except Exception:  # noqa: BLE001 - any import-time failure means we cannot judge its attributes
        return None


def package_of(path):
    """Package parts of a module path: pkg/mod.py and pkg/__init__.py both belong to package pkg."""
    return path.split("/")[:-1]


def absolute(node, path):
    if not node.level:
        return node.module or ""
    base = package_of(path)
    base = base[:len(base) - (node.level - 1)] if node.level > 1 else base
    return ".".join([*base, *([node.module] if node.module else [])])


def resolve(expr, bound):
    """The module a Name or dotted Attribute chain refers to, or None."""
    if isinstance(expr, ast.Name):
        target = bound.get(expr.id)
    elif isinstance(expr, ast.Attribute):
        owner = resolve(expr.value, bound)
        target = getattr(owner, expr.attr, None) if owner is not None else None
    else:
        return None
    return target if inspect.ismodule(target) else None


def probe(path):
    findings = []
    with open(path, encoding="utf-8") as stream:
        tree = ast.parse(stream.read(), path)
    bound = {}  # local name -> module object, or a callable imported with from-import

    def report(node, kind, name):
        findings.append({"path": path, "line": getattr(node, "lineno", 0), "kind": kind, "name": name})

    for node in unguarded_imports(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if find_spec(alias.name) is None:
                    report(node, "missing-module", alias.name)
                    continue
                local = alias.asname or alias.name.split(".")[0]
                module = load(alias.name if alias.asname else alias.name.split(".")[0])
                if module is not None:
                    bound[local] = module
        else:
            source = absolute(node, path)
            if not source or find_spec(source) is None:
                if source:
                    report(node, "missing-module", source)
                continue
            module = load(source)
            if module is None:
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                if hasattr(module, alias.name):
                    bound[alias.asname or alias.name] = getattr(module, alias.name)
                elif find_spec(f"{source}.{alias.name}") is None:
                    report(node, "missing-name", f"{source}.{alias.name}")
                else:
                    submodule = load(f"{source}.{alias.name}")
                    if submodule is not None:
                        bound[alias.asname or alias.name] = submodule
    assigned = {target.id for node in ast.walk(tree) for target in getattr(node, "targets", [])
                if isinstance(target, ast.Name)}
    assigned |= {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                                             ast.ClassDef))}
    assigned |= {node.arg for node in ast.walk(tree) if isinstance(node, ast.arg)}
    for name in assigned:
        bound.pop(name, None)  # a rebound name may no longer refer to the imported module
    seen = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            target = resolve(node.value, bound)
            if inspect.ismodule(target) and not hasattr(target, node.attr) \
                    and find_spec(f"{target.__name__}.{node.attr}") is None:
                key = ("missing-attribute", f"{target.__name__}.{node.attr}")
                if key not in seen:
                    seen.add(key)
                    report(node, *key)
        if isinstance(node, ast.Call) and node.keywords:
            func, label = None, ""
            if isinstance(node.func, ast.Name) and node.func.id in bound and not inspect.ismodule(bound[node.func.id]):
                func, label = bound[node.func.id], node.func.id
            elif isinstance(node.func, ast.Attribute) and inspect.ismodule(resolve(node.func.value, bound)):
                owner = resolve(node.func.value, bound)
                func = getattr(owner, node.func.attr, None)
                label = f"{owner.__name__}.{node.func.attr}"
            if not callable(func):
                continue
            try:
                parameters = inspect.signature(func).parameters.values()
            except (TypeError, ValueError):
                continue
            if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters):
                continue
            names = {p.name for p in parameters if p.kind is not inspect.Parameter.POSITIONAL_ONLY}
            for keyword in node.keywords:
                if keyword.arg and keyword.arg not in names:
                    key = ("unexpected-keyword", f"{label}({keyword.arg}=...)")
                    if key not in seen:
                        seen.add(key)
                        report(node, *key)
    return findings


def main(paths):
    sys.path.insert(0, ".")
    out, sys.stdout = sys.stdout, sys.stderr  # imported modules may print; keep stdout for the JSON result
    findings, errors = [], []
    for path in paths:
        try:
            findings.extend(probe(path))
        except (OSError, SyntaxError, ValueError, RecursionError) as exc:
            errors.append({"path": path, "error": f"{type(exc).__name__}: {exc}"[:300]})
    out.write(json.dumps({"findings": findings, "errors": errors}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
