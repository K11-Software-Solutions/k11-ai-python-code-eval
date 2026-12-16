"""Mutation testing of a task's tests: do they reject wrong versions of the reference fix?

A benchmark task is only as good as its tests. If a test suite also passes when the reference fix is
subtly wrong (``<`` instead of ``<=``, ``+ 1`` dropped, ``and`` instead of ``or``), a model can pass it with a
wrong fix. This module makes small, deterministic changes ("mutants") to the Python lines that the
reference fix added or changed, so the collector can run the suite against each one. A mutant is
**killed** when at least one test fails and **survives** when every test still passes. The share of killed
mutants is the task's mutation score.

Only the reference fix's own lines are mutated, so the score measures how tightly the tests pin down the
fix, not the coverage of the whole project. Mutants are made by replacing one AST node's source text, so
the rest of the file (comments, formatting) is unchanged. Equivalent mutants (changes that do not alter
behavior) can survive legitimately; a reviewer should read the surviving list before blaming the tests.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import difflib


DEFAULT_LIMIT = 20
MAX_LIMIT = 200
MAX_SOURCE = 1024 * 1024

COMPARE_SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq,
                ast.NotEq: ast.Eq, ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.In: ast.NotIn, ast.NotIn: ast.In}
BINOP_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.FloorDiv, ast.Div: ast.Mult,
              ast.FloorDiv: ast.Div, ast.Mod: ast.FloorDiv, ast.Pow: ast.Mult}
BOOLOP_SWAP = {ast.And: ast.Or, ast.Or: ast.And}
SYMBOL = {ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=", ast.Is: "is",
          ast.IsNot: "is not", ast.In: "in", ast.NotIn: "not in", ast.Add: "+", ast.Sub: "-", ast.Mult: "*",
          ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%", ast.Pow: "**", ast.And: "and", ast.Or: "or"}


@dataclass(frozen=True)
class Mutant:
    path: str
    line: int
    operator: str
    description: str
    source: bytes

    def record(self, number):
        return {"id": f"m{number}", "path": self.path, "line": self.line, "operator": self.operator,
                "description": self.description}


def changed_lines(before: str, after: str) -> set[int]:
    """1-based line numbers in after that are new or changed compared with before."""
    lines = set()
    matcher = difflib.SequenceMatcher(None, before.splitlines(), after.splitlines(), autojunk=False)
    for tag, _, _, start, end in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            lines.update(range(start + 1, end + 1))
    return lines


def _offsets(source: bytes):
    starts, total = [], 0
    for line in source.splitlines(keepends=True):
        starts.append(total)
        total += len(line)
    starts.append(total)
    return starts


def _span(node, starts):
    return (starts[node.lineno - 1] + node.col_offset, starts[node.end_lineno - 1] + node.end_col_offset)


def _candidates(tree, lines):
    """Yield (node to replace, replacement node or text, operator, description) for nodes on changed lines."""
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) not in lines:
            continue
        if isinstance(node, ast.Compare):
            for index, op in enumerate(node.ops):
                swap = COMPARE_SWAP.get(type(op))
                if swap:
                    ops = list(node.ops)
                    ops[index] = swap()
                    yield node, ast.Compare(node.left, ops, node.comparators), "compare", \
                        f"{SYMBOL[type(op)]} -> {SYMBOL[swap]}"
        elif isinstance(node, ast.BinOp) and type(node.op) in BINOP_SWAP:
            swap = BINOP_SWAP[type(node.op)]
            yield node, ast.BinOp(node.left, swap(), node.right), "arithmetic", f"{SYMBOL[type(node.op)]} -> {SYMBOL[swap]}"
        elif isinstance(node, ast.BoolOp):
            swap = BOOLOP_SWAP[type(node.op)]
            yield node, ast.BoolOp(swap(), node.values), "boolean", f"{SYMBOL[type(node.op)]} -> {SYMBOL[swap]}"
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            yield node, node.operand, "negation", "remove not"
        elif isinstance(node, ast.Constant) and type(node.value) is bool:
            yield node, ast.Constant(not node.value), "constant", f"{node.value} -> {not node.value}"
        elif isinstance(node, ast.Constant) and type(node.value) in (int, float):
            yield node, ast.Constant(node.value + 1), "constant", f"{node.value!r} -> {node.value + 1!r}"
            if node.value != 0:
                yield node, ast.Constant(0 if type(node.value) is int else 0.0), "constant", f"{node.value!r} -> 0"
        elif isinstance(node, ast.If):
            yield node.test, ast.UnaryOp(ast.Not(), node.test), "condition", "negate the if condition"
        elif isinstance(node, ast.Return) and node.value is not None and not (
                isinstance(node.value, ast.Constant) and node.value.value is None):
            yield node.value, ast.Constant(None), "return", "return None"
        elif isinstance(node, ast.AugAssign) and type(node.op) in BINOP_SWAP:
            swap = BINOP_SWAP[type(node.op)]
            yield node, ast.AugAssign(node.target, swap(), node.value), "arithmetic", \
                f"{SYMBOL[type(node.op)]}= -> {SYMBOL[swap]}="


def mutants_for_source(path: str, source: bytes, lines: set[int]) -> list[Mutant]:
    """Every valid single-change mutant of source on the given lines, in source order."""
    if len(source) > MAX_SOURCE or not lines:
        return []
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    original = ast.dump(tree)
    starts = _offsets(source)
    found, seen = [], set()
    for node, replacement, operator, description in _candidates(tree, lines):
        start, end = _span(node, starts)
        text = ast.unparse(replacement)
        if not isinstance(node, ast.stmt):
            text = f"({text})"
        mutated = source[:start] + text.encode("utf-8") + source[end:]
        if mutated in seen:
            continue
        try:
            if ast.dump(ast.parse(mutated)) == original:
                continue
        except (SyntaxError, ValueError):
            continue
        seen.add(mutated)
        found.append(Mutant(path, node.lineno, operator, f"line {node.lineno}: {description}", mutated))
    found.sort(key=lambda m: (m.line, m.operator, m.description))
    return found


def select(mutants: list[Mutant], limit: int) -> list[Mutant]:
    """At most limit mutants, spread evenly over the list so every changed region is sampled."""
    if len(mutants) <= limit:
        return list(mutants)
    step = len(mutants) / limit
    return [mutants[int(index * step)] for index in range(limit)]


def mutants_for_files(pairs, limit=DEFAULT_LIMIT) -> list[Mutant]:
    """pairs: iterable of (path, before_bytes_or_None, after_bytes) for the reference fix's Python files."""
    found = []
    for path, before, after in sorted(pairs, key=lambda item: item[0]):
        if not path.endswith(".py"):
            continue
        old = (before or b"").decode("utf-8", "replace")
        lines = changed_lines(old, after.decode("utf-8", "replace"))
        found.extend(mutants_for_source(path, after, lines))
    return select(found, limit)


def summarize(results):
    """results: list of {"mutant": record, "outcome": killed | survived | error}. Returns the score block."""
    killed = sum(item["outcome"] == "killed" for item in results)
    survived = [item["mutant"] for item in results if item["outcome"] == "survived"]
    errors = sum(item["outcome"] == "error" for item in results)
    counted = killed + len(survived)
    return {"mutants": len(results), "killed": killed, "survived": len(survived), "errors": errors,
            "score": round(killed / counted, 3) if counted else None, "surviving": survived[:20]}
