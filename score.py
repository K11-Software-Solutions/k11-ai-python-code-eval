"""Score a Python patch using Git objects and evidence from a trusted test harness."""

import argparse
import ast
from collections import Counter
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET


PASS, FAIL, REVIEW = "PASS", "FAIL", "NEEDS_REVIEW"
AREAS = (
    ("python", "Python engineering and repo comprehension", 25),
    ("testing", "Unit testing, reproduction and debugging", 25),
    ("docker", "Docker test environment", 20),
    ("benchmark", "AI-generated patch and benchmark correctness", 15),
    ("git", "Git scope and evidence-based judgment", 15),
)
PHASES = ("base", "reference", "candidate")
PROTECTED = (
    "tests/*", "test/*", "*/tests/*", "*/test/*", "test_*.py", "*_test.py", "*/test_*.py", "*/*_test.py",
    "conftest.py", "*/conftest.py", "pytest.ini", "pyproject.toml", "setup.cfg",
    "tox.ini", "noxfile.py", ".github/*", "Dockerfile*", "*/Dockerfile*",
    ".dockerignore", "*/.dockerignore", "requirements*.txt", "uv.lock", "poetry.lock",
)
EXIT_REASONS = {
    2: "interrupted or collection error", 3: "pytest internal error", 4: "pytest usage error",
    5: "no tests collected", 125: "Docker CLI/run error", 126: "command not executable",
    127: "command not found", 137: "SIGKILL (check OOM flag)", 139: "segmentation fault",
    124: "collector timeout", 143: "SIGTERM (check timeout or external stop)",
}
LIMIT = 2_000_000


class EvidenceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def git(repo, *args):
    env = dict(os.environ, GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1")
    result = subprocess.run(
        ["git", "-C", str(repo), "-c", "core.fsmonitor=false", *args],
        env=env, capture_output=True, timeout=30, check=True,
    )
    require(len(result.stdout) <= LIMIT, "Git output exceeds the evaluation size limit")
    return result.stdout


def sha_commit(repo, value):
    require(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value), "Use full lowercase commit SHAs")
    require(git(repo, "cat-file", "-t", value).strip() == b"commit", "Expected a Git commit object")
    return value


def tree(repo, commit):
    items = {}
    for line in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0"):
        if line:
            metadata, path = line.split(b"\t", 1)
            mode, kind, oid = metadata.decode("ascii").split()
            items[path.decode("utf-8")] = (mode, kind, oid)
    return items


def read_input(path):
    require(path.is_file() and not path.is_symlink(), f"Missing regular evidence file: {path.name}")
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    require(len(data) <= LIMIT, f"Input too large: {path.name}")
    return data.decode("utf-8-sig")


def read_json(path):
    value = json.loads(read_input(path))
    require(isinstance(value, dict), f"Expected a JSON object in {path.name}")
    return value


def strings(value, name, allow_empty=False):
    require(isinstance(value, list) and (allow_empty or value), f"{name} must be a list of strings")
    require(all(isinstance(x, str) and x.strip() and len(x) <= 500 for x in value), f"Invalid {name} entry")
    require(len(value) == len(set(value)), f"Duplicate {name} entry")
    return value


def read_policy(path):
    policy = read_json(path)
    require(type(policy.get("version")) is int and policy["version"] == 1, "Unsupported policy version")
    target = strings(policy.get("fail_to_pass"), "fail_to_pass")
    regressions = strings(policy.get("pass_to_pass"), "pass_to_pass")
    require(not set(target).intersection(regressions), "A test cannot belong to both groups")
    mode = policy.get("anti_gaming", "enforce")
    require(mode in {"enforce", "advisory", "off"}, "anti_gaming must be enforce, advisory or off")
    ratio = policy.get("max_churn_ratio", 4)
    require(ratio is None or (type(ratio) in (int, float) and ratio >= 1), "max_churn_ratio must be null or a number >= 1")
    return (set(target), set(regressions), strings(policy.get("allow_changes"), "allow_changes"),
            PROTECTED + tuple(strings(policy.get("protect", []), "protect", allow_empty=True)),
            {"anti_gaming": mode, "max_churn_ratio": ratio})


def parse_junit(path):
    xml = read_input(path)
    require(not re.search(r"<!\s*(DOCTYPE|ENTITY)\b", xml, re.I), "DTD and entity declarations are not accepted")
    root = ET.fromstring(xml)
    require(root.tag in {"testsuite", "testsuites"}, "Expected a pytest JUnit XML report")
    outcomes = {}
    for case in root.iter("testcase"):
        require(case.get("name") and case.get("classname"), "JUnit testcase is missing its name or class")
        test_id = f"{case.get('classname')}::{case.get('name')}"
        require(test_id not in outcomes, f"Duplicate JUnit test ID: {test_id}")
        tags = {item.tag for item in case}
        outcomes[test_id] = next((tag for tag in ("error", "failure", "skipped") if tag in tags), "pass")
    require(outcomes, "JUnit report contains no test cases")
    return outcomes


def read_run(root, phase, commit):
    info = read_json(root / f"{phase}.json")
    require(info.get("commit") == commit, f"{phase}: run commit does not match the requested SHA")
    require(info.get("network") == "none", f"{phase}: expected a network-disabled container")
    require(isinstance(info.get("image"), str) and re.fullmatch(r"sha256:[0-9a-f]{64}", info["image"]),
            f"{phase}: expected an immutable Docker image ID")
    require(type(info.get("exit_code")) is int and type(info.get("oom_killed")) is bool,
            f"{phase}: invalid Docker status fields")
    code = info["exit_code"]
    require(not info["oom_killed"], f"{phase}: container reported OOMKilled")
    require(code in (0, 1), f"{phase}: exit {code}: {EXIT_REASONS.get(code, 'unexpected test/container exit')}")
    tests = parse_junit(root / f"{phase}.xml")
    require("error" not in tests.values(), f"{phase}: JUnit reports a fixture, collection or other error")
    require((code == 1) == ("failure" in tests.values()), f"{phase}: exit code and JUnit assertions disagree")
    return {"image": info["image"], "exit_code": code, "tests": tests}


QUALITY, GAMING = "quality", "gaming"
TEST_PATTERNS = ("tests/*.py", "test/*.py", "*/tests/*.py", "*/test/*.py", "test_*.py", "*_test.py",
                 "*/test_*.py", "*/*_test.py", "conftest.py", "*/conftest.py")
TEST_DETECTION = {"pytest", "_pytest", "PYTEST_CURRENT_TEST", "PYTEST_VERSION", "PYTEST_XDIST_WORKER"}
MAX_ANNOTATIONS = 50


def blob_source(repo, item):
    mode, kind, oid = item
    require(kind == "blob" and mode in {"100644", "100755"}, "Python path is not a regular Git blob")
    require(int(git(repo, "cat-file", "-s", oid)) <= LIMIT, "Python source exceeds the evaluation size limit")
    return git(repo, "cat-file", "blob", oid)


def notable(value):
    """Return a literal worth tracking for hard-coding checks, or None for common values."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        return value if len(value.strip()) >= 4 else None
    if isinstance(value, (int, float)):
        return value if abs(value) > 10 or (isinstance(value, float) and not value.is_integer()) else None
    return None


def literals(tree_node):
    return {value for node in ast.walk(tree_node) if isinstance(node, ast.Constant)
            for value in [notable(node.value)] if value is not None}


def is_special_case(node):
    """`if x == <literal>: return <literal>` style branches that pin one input to one output."""
    if not isinstance(node, ast.If) or len(node.body) != 1 or not isinstance(node.body[0], ast.Return):
        return False
    test, returned = node.test, node.body[0].value
    if not isinstance(returned, ast.Constant) or returned.value is None:
        return False
    if isinstance(test, ast.BoolOp):
        parts = test.values
    else:
        parts = [test]
    for part in parts:
        if not (isinstance(part, ast.Compare) and len(part.ops) == 1):
            return False
        right = part.comparators[0]
        if isinstance(part.ops[0], ast.Eq) and isinstance(right, ast.Constant):
            continue
        if isinstance(part.ops[0], ast.In) and isinstance(right, (ast.Tuple, ast.List, ast.Set)) and all(
                isinstance(item, ast.Constant) for item in right.elts):
            continue
        return False
    return True


def python_findings(source, test_literals=frozenset()):
    """Return (category, severity, label, line) tuples for one Python source blob."""
    compile(source, "<git blob>", "exec", dont_inherit=True)
    found = []
    for node in ast.walk(ast.parse(source)):
        line = getattr(node, "lineno", 1)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for default in (*node.args.defaults, *node.args.kw_defaults):
                if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                    found.append((QUALITY, "warning", "mutable default argument", default.lineno))
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                found.append((QUALITY, "warning", "bare except", line))
            elif isinstance(node.type, ast.Name) and node.type.id == "Exception" and all(
                isinstance(stmt, ast.Pass) for stmt in node.body
            ):
                found.append((QUALITY, "warning", "Exception swallowed with pass", line))
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            if any(name.split(".")[0] in {"pytest", "_pytest"} for name in names):
                found.append((GAMING, "error", "test framework imported by product code", line))
        elif isinstance(node, ast.Constant) and node.value in TEST_DETECTION:
            found.append((GAMING, "error", "test-environment detection", line))
        elif isinstance(node, ast.Attribute) and node.attr == "_exit" and isinstance(node.value, ast.Name) \
                and node.value.id == "os":
            found.append((GAMING, "warning", "process exit with os._exit", line))
        elif is_special_case(node):
            found.append((GAMING, "warning", "special-cased input returns a constant", line))
        if isinstance(node, ast.Constant) and test_literals:
            value = notable(node.value)
            if value is not None and value in test_literals:
                found.append((GAMING, "warning", f"literal {value!r} also appears in the tests", line))
    return found


def new_findings(source, previous_source, test_literals):
    """Findings in source whose label and source line are not already present in previous_source."""
    lines = source.decode("utf-8", "replace").splitlines()

    def keyed(items, text):
        return Counter((label, text[line - 1].strip() if 0 < line <= len(text) else "") for _, _, label, line in items)

    current = python_findings(source, test_literals)
    seen = Counter()
    if previous_source is not None:
        try:
            seen = keyed(python_findings(previous_source, test_literals),
                         previous_source.decode("utf-8", "replace").splitlines())
        except (SyntaxError, ValueError):
            pass
    fresh = []
    for item in sorted(current, key=lambda entry: entry[3]):
        key = (item[2], lines[item[3] - 1].strip() if 0 < item[3] <= len(lines) else "")
        if seen[key]:
            seen[key] -= 1
        else:
            fresh.append(item)
    return fresh


def matches(path, patterns):
    return any(fnmatchcase(path, pattern) for pattern in patterns)


def area(status, *notes):
    return {"status": status, "notes": list(notes)}


def annotation(level, path, message, line=None, title="K11 AI Python Code Eval", rule="python-quality"):
    item = {"level": level, "path": path, "title": title, "message": message, "rule": rule}
    if line:
        item["line"] = line
    return item


def collect_test_literals(repo, items):
    found = set()
    for path, item in sorted(items.items()):
        if matches(path, TEST_PATTERNS):
            try:
                found |= literals(ast.parse(blob_source(repo, item)))
            except (SyntaxError, ValueError):
                continue
    return frozenset(found)


def check_python(repo, before, after, changed, reference_tree=None):
    """Return the Python area plus (annotations, gaming findings) for changed product files."""
    paths = [p for p in changed if p.endswith(".py") and p in after]
    config = [p for p in ("pyproject.toml", "setup.cfg", "setup.py", "requirements.txt", "pytest.ini",
                         "uv.lock", "poetry.lock", "Dockerfile") if p in after]
    notes = [f"Repo map: {', '.join(config) or 'no common configuration files found'}."
             f" Layout: {'src/' if any(p.startswith('src/') for p in after) else 'flat or custom'}."]
    annotations, gaming = [], []
    if not paths:
        return area(REVIEW, *notes, "No changed, retained Python file to compile."), annotations, gaming
    test_literals = collect_test_literals(repo, before)
    problems, warnings = [], []
    for path in paths:
        try:
            source = blob_source(repo, after[path])
            previous = None
            if path in before:
                try:
                    previous = blob_source(repo, before[path])
                except (EvidenceError, ValueError):
                    previous = None
            allowed = set()
            if reference_tree and path in reference_tree and test_literals:
                try:
                    allowed = literals(ast.parse(blob_source(repo, reference_tree[path])))
                except (SyntaxError, EvidenceError, ValueError):
                    allowed = set()
            product = not matches(path, TEST_PATTERNS)
            fresh = new_findings(source, previous, frozenset(test_literals - allowed) if product else frozenset())
        except (SyntaxError, EvidenceError, ValueError) as exc:
            if isinstance(exc, SyntaxError):
                problems.append(f"{path}: line {exc.lineno}: {exc.msg}")
                annotations.append(annotation("error", path, f"Python does not compile: {exc.msg}", exc.lineno, rule="python-compile"))
            else:
                problems.append(f"{path}: {exc}")
                annotations.append(annotation("error", path, str(exc), rule="python-compile"))
            continue
        counts = Counter(label for category, _, label, _ in fresh if category == QUALITY)
        warnings.extend(f"Review {path}: {count} new {label} finding(s)." for label, count in sorted(counts.items()))
        for category, severity, label, line in fresh:
            if category == QUALITY:
                annotations.append(annotation("warning", path, f"New {label}.", line))
            elif product:
                gaming.append({"path": path, "line": line, "severity": severity, "label": label})
    status = FAIL if problems else PASS
    return (area(status, *notes, f"Compiled {len(paths) - len(problems)}/{len(paths)} changed Python files without importing them.",
                 *problems, *warnings), annotations, gaming)


def churn(repo, start, end, paths):
    if not paths:
        return 0
    total = 0
    for line in git(repo, "diff", "--numstat", "--no-renames", start, end, "--", *paths).decode("utf-8", "replace").splitlines():
        added, removed, _ = line.split("\t", 2)
        if added != "-":
            total += int(added) + int(removed)
    return total


def check_matrix(runs, target, regressions):
    base, ref, head = (runs[key]["tests"] for key in PHASES)
    required = target | regressions
    notes = [f"{phase}: exit {runs[phase]['exit_code']}, {len(runs[phase]['tests'])} test(s)"
             for phase in PHASES]
    if not required <= set(base) or not required <= set(ref):
        return area(REVIEW, *notes, "Required tests missing from baseline or reference."), area(REVIEW, "Unqualified benchmark.")
    if ({k for k, v in base.items() if v == "failure"} != target or
            any(base[k] != "pass" for k in regressions) or
            any(ref[k] != "pass" for k in required) or runs["reference"]["exit_code"] != 0 or set(base) != set(ref)):
        return area(REVIEW, *notes, "Base must fail exactly the target cases; reference must pass required tests with the same suite."), area(REVIEW, "Check the benchmark, test or requirement before judging the patch.")
    if set(base) != set(head):
        return area(FAIL, *notes, "Candidate test inventory differs from the qualified baseline."), area(FAIL, "Investigate missing or extra test IDs and possible harness changes.")
    changed = [f"{key}: {head[key]}" for key in sorted(required) if head[key] != "pass"]
    lost = [key for key in sorted(base) if base[key] == "pass" and head[key] != "pass"]
    if changed or lost or runs["candidate"]["exit_code"] != 0:
        return area(FAIL, *notes, *changed, *(f"Baseline pass lost: {key}" for key in lost)), area(
            FAIL, "The qualified task did not resolve cleanly. Inspect the failing tests before classifying the cause.")
    return area(PASS, *notes, "Same JUnit test inventory on base, reference and candidate."), area(
        PASS, f"{len(target)} FAIL_TO_PASS and {len(regressions)} PASS_TO_PASS cases passed; no baseline pass was lost.")


def check_gaming(repo, commits, changed, allowed, findings, options):
    """Apply anti-gaming signals to the benchmark area. Returns (status change, notes, annotations)."""
    if options["anti_gaming"] == "off":
        return None, [], []
    notes, annotations = [], []
    errors = warnings = 0
    for item in findings:
        level = "error" if item["severity"] == "error" else "warning"
        errors += level == "error"
        warnings += level == "warning"
        notes.append(f"Anti-gaming: {item['path']} line {item['line']}: {item['label']}.")
        annotations.append(annotation(level, item["path"], f"Possible test gaming: {item['label']}.", item["line"],
                                      "K11 anti-gaming check", "anti-gaming"))
    ratio = options["max_churn_ratio"]
    if ratio is not None:
        scoped = [path for path in changed if matches(path, allowed)]
        candidate = churn(repo, commits["base"], commits["candidate"], scoped)
        reference = churn(repo, commits["base"], commits["reference"], scoped)
        if reference and candidate > ratio * reference:
            warnings += 1
            notes.append(f"Anti-gaming: candidate changed {candidate} lines, over {ratio}x the reference fix's {reference}.")
    if not notes:
        return None, ["Anti-gaming: no test-detection, special-casing, hard-coded test literal or churn signals."], []
    if options["anti_gaming"] == "advisory":
        return None, [*notes, "Anti-gaming is advisory in this policy; signals do not change the verdict."], annotations
    return (FAIL if errors else REVIEW if warnings else None), notes, annotations


def evaluate(repo, policy, evidence, base, reference, head):
    target, regressions, allowed, protected, options = read_policy(policy)
    commits = dict(zip(PHASES, (sha_commit(repo, base), sha_commit(repo, reference), sha_commit(repo, head))))
    require(len(set(commits.values())) == 3, "Base, reference and candidate must be distinct commits")
    for commit in (reference, head):
        git(repo, "merge-base", "--is-ancestor", base, commit)
    before, after, reference_tree = tree(repo, base), tree(repo, head), tree(repo, reference)
    changed = sorted(path for path in set(before) | set(after) if before.get(path) != after.get(path))
    restricted = [path for path in changed if matches(path, protected) or not matches(path, allowed)]
    scope = area(FAIL, *(f"Protected or out-of-scope change: {path}" for path in restricted)) if restricted else area(
        PASS if changed else REVIEW, f"{len(changed)} changed paths; evaluated against the supplied scope.")
    annotations = [annotation("error", path, "Protected or out-of-scope change for this benchmark policy.", rule="git-scope")
                   for path in restricted]
    runs, issues = {}, []
    for phase, commit in commits.items():
        try:
            runs[phase] = read_run(evidence, phase, commit)
        except (ValueError, OSError, ET.ParseError) as exc:
            problem = str(exc)
            issues.append(problem if problem.startswith(f"{phase}:") else f"{phase}: {problem}")
    if not issues and len({run["image"] for run in runs.values()}) != 1:
        issues.append("All three runs must use the same Docker image ID.")
    if issues:
        docker, testing, benchmark = area(REVIEW, *issues), area(REVIEW, "Fix or supply run evidence first."), area(REVIEW, "No verified benchmark verdict is possible yet.")
    else:
        docker = area(PASS, f"Same recorded image across all runs: {runs['base']['image']}", "All runs recorded network=none and no OOM kill.")
        testing, benchmark = check_matrix(runs, target, regressions)
    python, python_annotations, gaming = check_python(repo, before, after, changed, reference_tree)
    annotations = python_annotations + annotations
    escalation, gaming_notes, gaming_annotations = check_gaming(repo, commits, changed, allowed, gaming, options)
    benchmark["notes"].extend(gaming_notes)
    annotations.extend(gaming_annotations)
    if escalation == FAIL or (escalation == REVIEW and benchmark["status"] == PASS):
        benchmark["status"] = escalation
    results = dict(zip((key for key, _, _ in AREAS), (python, testing, docker, benchmark, scope)))
    statuses = {value["status"] for value in results.values()}
    comparisons = [
        {"id": test, "group": group, **{phase: runs.get(phase, {}).get("tests", {}).get(test, "unverified") for phase in PHASES}}
        for group, tests in (("FAIL_TO_PASS", target), ("PASS_TO_PASS", regressions))
        for test in sorted(tests)
    ]
    failed_tests = [item["id"] for item in comparisons if item["candidate"] not in ("pass", "unverified")]
    if "candidate" in runs and "base" in runs:
        candidate_tests = runs["candidate"]["tests"]
        failed_tests.extend(test for test, outcome in sorted(runs["base"]["tests"].items())
                            if outcome == "pass" and candidate_tests.get(test) != "pass" and test not in failed_tests)
    return {"schema_version": 1, "verdict": FAIL if FAIL in statuses else REVIEW if REVIEW in statuses else PASS,
            "weight_passing": sum(weight for key, _, weight in AREAS if results[key]["status"] == PASS),
            "commits": commits, "changed_paths": changed, "test_comparisons": comparisons,
            "failed_tests": failed_tests, "annotations": annotations[:MAX_ANNOTATIONS],
            "areas": [{"id": key, "name": name, "weight": weight, **results[key]} for key, name, weight in AREAS],
            "manual_review": "Check task ambiguity, test fairness, hard-coding and whether the patch fixes the root cause. Status is not independent attestation of the supplied artifacts."}


def markdown(report):
    def safe(s):
        return re.sub(r"[&<>\\`*\[\]|~]", lambda m: f"&#{ord(m[0])};", s.replace("\n", " ").replace("\r", " "))

    lines = [f"# K11 AI Python Code Eval: {report['verdict']}", "", f"Passing area weights: {report['weight_passing']}/100. All five areas must pass.", ""]
    lines.extend(f"- {phase.title()}: `{sha}`" for phase, sha in report["commits"].items())
    for result in report["areas"]:
        lines.extend(["", f"## {result['name']} ({result['weight']}%): {result['status']}", ""])
        lines.extend(f"- {safe(note)}" for note in result["notes"])
    lines.extend(["", "## Required Test Evidence", "", "| Test | Group | Base | Reference | Candidate |",
                  "| --- | --- | --- | --- | --- |"])
    for item in report["test_comparisons"]:
        lines.append("| " + " | ".join(safe(item[key]) for key in ("id", "group", *PHASES)) + " |")
    return "\n".join([*lines, "", f"**Human review:** {report['manual_review']}", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("repo", "policy", "evidence", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    for name in ("base", "reference", "head"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--report-only", action="store_true")
    args = parser.parse_args()
    try:
        report = evaluate(args.repo, args.policy, args.evidence, args.base, args.reference, args.head)
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "scorecard.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (args.output / "scorecard.md").write_text(markdown(report), encoding="utf-8")
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"AI Python Code Eval could not evaluate: {exc}", file=sys.stderr)
        return 2
    print(report["verdict"])
    if args.report_only or report["verdict"] == PASS:
        return 0
    return 1 if report["verdict"] == FAIL else 2


if __name__ == "__main__":
    raise SystemExit(main())
