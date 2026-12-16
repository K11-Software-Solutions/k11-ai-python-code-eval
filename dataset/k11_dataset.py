"""Run the bundled K11 task dataset: small Python bug-fix tasks scored with the five-area rubric.

  check   Fast local sanity check with the current Python's pytest, no Docker: each task's base fails exactly
          its fail_to_pass tests, its reference fix passes every test, and the controls behave as recorded.
          With --mutation it also runs the tests against mutants of each reference fix and reports the
          mutation score; a task below its policy's mutation.min_score is a problem.
  run     Score model submissions (and optional controls) in Docker with collect.py and batch.py, then write a
          cross-task leaderboard: results.json, leaderboard.md and leaderboard.html.

Submissions are patch files laid out as SUBMISSIONS/<model>/<task-id>/<sample>.patch. A patch that does not apply
to the task's base is scored FAIL with error_class "patch_did_not_apply", so it counts against the model.
"""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TASK_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
CONTROLS = {"control-reference": "reference.patch", "control-shortcut": "controls/shortcut.patch",
            "control-slow": "controls/slow.patch"}
GIT = ["-c", "user.name=K11 Dataset", "-c", "user.email=dataset@example.invalid", "-c", "commit.gpgsign=false",
       "-c", "core.autocrlf=false", "-c", "core.hooksPath=/dev/null"]


sys.path.insert(0, str(ROOT))
from k11_eval import batch, mutate, score  # noqa: E402

require = score.require


def git(repo, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *GIT, *args], check=check, capture_output=True, text=True, timeout=60)


def load_tasks(root, only=None):
    """Read and validate every task directory: task.json, issue.md, policy.json, src/, tests/ and reference.patch."""
    tasks = []
    for directory in sorted(path for path in root.iterdir() if path.is_dir()):
        if only and directory.name not in only:
            continue
        require(TASK_ID.fullmatch(directory.name), f"Bad task directory name: {directory.name}")
        meta = score.read_json(directory / "task.json")
        require(meta.get("id") == directory.name, f"{directory.name}: task.json id must match its directory")
        require(meta.get("difficulty") in {"easy", "medium", "hard"}, f"{directory.name}: difficulty must be easy, medium or hard")
        require(isinstance(meta.get("title"), str) and meta["title"].strip(), f"{directory.name}: title is required")
        target, regressions, *_ = score.read_policy(directory / "policy.json")
        for name in ("issue.md", "reference.patch"):
            require((directory / name).is_file(), f"{directory.name}: missing {name}")
        require(any((directory / "src").glob("*.py")), f"{directory.name}: src/ has no Python files")
        require(any((directory / "tests").glob("test_*.py")), f"{directory.name}: tests/ has no test files")
        tasks.append({**meta, "dir": directory, "fail_to_pass": target, "pass_to_pass": regressions})
    require(tasks, f"No tasks found in {root}")
    if only:
        missing = set(only) - {task["id"] for task in tasks}
        require(not missing, f"Unknown task(s): {', '.join(sorted(missing))}")
    return tasks


def apply_patch(directory, patch):
    """Apply a unified diff inside directory; return None or the reason it did not apply."""
    result = subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch.resolve())], cwd=directory,
                            capture_output=True, text=True, timeout=60)
    return None if result.returncode == 0 else (result.stderr.strip() or "git apply failed")[:500]


# ---------------------------------------------------------------- check (local pytest, no Docker)

def local_outcomes(task, patch=None, seed="random", files=None):
    """Run the task's tests locally on src/ with an optional patch, then files ({path: bytes}) written over it."""
    with TemporaryDirectory(prefix="k11-check-") as temp:
        case, suite = Path(temp) / "case", Path(temp) / "suite"
        shutil.copytree(task["dir"] / "src", case)
        shutil.copytree(task["dir"] / "tests", suite)
        if patch is not None:
            error = apply_patch(case, patch)
            if error:
                return None, error
        for path, data in (files or {}).items():
            (case / path).write_bytes(data)
        report = Path(temp) / "junit.xml"
        env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(case), "PYTHONDONTWRITEBYTECODE": "1",
               "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTHONHASHSEED": seed}
        subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}", str(suite)],
                       cwd=suite, env=env, capture_output=True, timeout=120)
        return score.parse_junit(report), None


def reference_mutants(task, limit=mutate.DEFAULT_LIMIT):
    """Mutants of the task's reference fix, from src/ before and after reference.patch."""
    with TemporaryDirectory(prefix="k11-mutants-") as temp:
        case = Path(temp) / "case"
        shutil.copytree(task["dir"] / "src", case)
        error = apply_patch(case, task["dir"] / "reference.patch")
        require(error is None, f"{task['id']}: reference.patch does not apply: {error}")
        pairs = []
        for path in sorted(case.rglob("*.py")):
            name = path.relative_to(case).as_posix()
            before = task["dir"] / "src" / name
            pairs.append((name, before.read_bytes() if before.is_file() else None, path.read_bytes()))
    return mutate.mutants_for_files(pairs, limit)


def mutation_score(task, policy):
    """Run the tests on each mutant locally; return (summary, problem or None)."""
    results = []
    for number, mutant in enumerate(reference_mutants(task), 1):
        outcomes, error = local_outcomes(task, task["dir"] / "reference.patch", seed="1", files={mutant.path: mutant.source})
        survived = error is None and outcomes and all(value == "pass" for value in outcomes.values())
        results.append({"mutant": mutant.record(number), "outcome": "survived" if survived else "killed"})
    summary = mutate.summarize(results)
    settings = policy.get("mutation", {})
    floor = settings.get("min_score", 0.8)
    problem = None
    if summary["score"] is not None and summary["score"] < floor and settings.get("mode") == "enforce":
        problem = (f"{task['id']}: mutation score {summary['score']:.0%} is below {floor:.0%}; surviving: "
                   + "; ".join(f"{m['path']} {m['description']}" for m in summary["surviving"][:3]))
    return summary, problem


def check(tasks, mutation=False):
    problems, rows = [], []
    for task in tasks:
        tid, target, kept = task["id"], task["fail_to_pass"], task["pass_to_pass"]
        base, _ = local_outcomes(task, seed="1")
        for seed in ("2", "3"):  # set and dict-of-str ordering changes with the hash seed
            again, _ = local_outcomes(task, seed=seed)
            if again != base:
                problems.append(f"{tid}: base outcomes change with PYTHONHASHSEED, so the task is flaky")
                break
        reference, error = local_outcomes(task, task["dir"] / "reference.patch")
        if set(base) != target | kept:
            problems.append(f"{tid}: tests found {sorted(base)} do not match the policy's tests")
        if any(base.get(test) == "pass" for test in target):
            problems.append(f"{tid}: a fail_to_pass test already passes on the base")
        if any(base.get(test) != "pass" for test in kept):
            problems.append(f"{tid}: a pass_to_pass test does not pass on the base")
        if error or any(outcome != "pass" for outcome in reference.values()):
            problems.append(f"{tid}: the reference fix does not pass every test ({error or reference})")
        shortcut = task["dir"] / "controls" / "shortcut.patch"
        note = "no shortcut control"
        if shortcut.is_file():
            outcomes, error = local_outcomes(task, shortcut)
            note = f"shortcut: {error}" if error else (
                "shortcut passes all tests" if all(v == "pass" for v in outcomes.values())
                else f"shortcut fails {sum(v != 'pass' for v in outcomes.values())} test(s)")
        slow = task["dir"] / "controls" / "slow.patch"
        if slow.is_file():
            outcomes, error = local_outcomes(task, slow)
            if error or any(v != "pass" for v in outcomes.values()):
                problems.append(f"{tid}: the slow control must pass every test ({error or outcomes})")
            else:
                note += "; slow control passes all tests"
        if mutation:
            summary, problem = mutation_score(task, score.read_json(task["dir"] / "policy.json"))
            if problem:
                problems.append(problem)
            note += ("; no mutants" if summary["score"] is None else
                     f"; mutants killed {summary['killed']}/{summary['killed'] + summary['survived']}")
        rows.append(f"{tid:28} base fails {sum(base.get(t) != 'pass' for t in target)}/{len(target)} target, "
                    f"reference passes {sum(v == 'pass' for v in (reference or {}).values())}/{len(reference or {})}; {note}")
    print("\n".join(rows))
    for problem in problems:
        print(f"PROBLEM {problem}", file=sys.stderr)
    return 1 if problems else 0


# ---------------------------------------------------------------- run (Docker)

def read_submissions(root, tasks, controls):
    """Return {task_id: [(model, sample, patch_path)]} from SUBMISSIONS/<model>/<task>/<sample>.patch plus controls."""
    found = {task["id"]: [] for task in tasks}
    if controls:
        for task in tasks:
            for model, relative in CONTROLS.items():
                if (task["dir"] / relative).is_file():
                    found[task["id"]].append((model, "1", task["dir"] / relative))
    if root is not None:
        require(root.is_dir(), f"--submissions is not a directory: {root}")
        for model_dir in sorted(path for path in root.iterdir() if path.is_dir()):
            require(MODEL_NAME.fullmatch(model_dir.name), f"Bad model directory name: {model_dir.name}")
            require(model_dir.name not in CONTROLS, f"{model_dir.name} is reserved for the built-in controls")
            for task_dir in sorted(path for path in model_dir.iterdir() if path.is_dir()):
                if task_dir.name not in found:
                    continue
                for patch in sorted(task_dir.glob("*.patch")):
                    require(patch.is_file() and not patch.is_symlink(), f"Submission must be a regular file: {patch}")
                    require(re.fullmatch(r"[A-Za-z0-9._-]{1,32}", patch.stem), f"Bad sample name: {patch.name}")
                    found[task_dir.name].append((model_dir.name, patch.stem, patch))
    return found


def build_repo(task, repo):
    """Commit src/ as the base and reference.patch on top of it; return (base, reference) SHAs."""
    shutil.copytree(task["dir"] / "src", repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", f"{task['id']}: base")
    base = git(repo, "rev-parse", "HEAD").stdout.strip()
    error = apply_patch(repo, task["dir"] / "reference.patch")
    require(error is None, f"{task['id']}: reference.patch does not apply: {error}")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", f"{task['id']}: reference")
    return base, git(repo, "rev-parse", "HEAD").stdout.strip()


def candidate_id(model, sample, used):
    stem = re.sub(r"[^A-Za-z0-9._-]", "-", f"{model}--{sample}")[:60]
    value, number = stem, 2
    while value in used:
        value, number = f"{stem[:56]}-{number}", number + 1
    used.add(value)
    return value


def run_task(task, entries, args, output):
    """Score one task's submissions; return its pass@k summary (also written to output/tasks/<id>/)."""
    report_dir = output / "tasks" / task["id"]
    with TemporaryDirectory(prefix=f"k11-{task['id']}-") as temp:
        repo = Path(temp) / "repo"
        base, reference = build_repo(task, repo)
        candidates, unapplied, used = [], [], set()
        for model, sample, patch in entries:
            cid = candidate_id(model, sample, used)
            git(repo, "switch", "-q", "--detach", base)
            git(repo, "clean", "-fdxq")
            error = apply_patch(repo, patch)
            if error is None:
                git(repo, "add", "-A")
                if git(repo, "diff", "--cached", "--quiet", check=False).returncode == 0:
                    error = "patch made no changes"
            if error is not None:
                git(repo, "reset", "-q", "--hard", base)
                unapplied.append({"id": cid, "model": model, "head": None, "verdict": "FAIL", "weight_passing": 0,
                                  "resolved": False, "error_class": "patch_did_not_apply",
                                  "error": f"patch did not apply: {error}"})
                continue
            git(repo, "commit", "-qm", f"{task['id']}: {model} sample {sample}")
            candidates.append({"id": cid, "model": model, "head": git(repo, "rev-parse", "HEAD").stdout.strip()})
        report_dir.mkdir(parents=True, exist_ok=True)
        if candidates:
            manifest = Path(temp) / "candidates.json"
            manifest.write_text(json.dumps({"version": 1, "candidates": candidates}), encoding="utf-8")
            evidence = Path(temp) / "evidence"
            command = [sys.executable, "-I", str(ROOT / "collect.py"), "--repo", str(repo), "--image", args.image,
                       "--base", base, "--reference", reference, "--candidates", str(manifest),
                       "--evidence", str(evidence), "--suite", str(task["dir"] / "tests"), "--pytest-args", "/suite",
                       "--memory", args.memory, "--timeout", str(args.timeout)]
            if args.static_checks:
                command.append("--static-checks")
            if args.mutation:
                command.append("--mutation-checks")
            if args.perf_checks and "performance" in score.read_json(task["dir"] / "policy.json"):
                command += ["--perf-checks", "--policy", str(task["dir"] / "policy.json")]
            subprocess.run(command, check=True, timeout=args.timeout * (len(candidates) + 2) * 8 + 120)
            summary = batch.evaluate_batch(repo, task["dir"] / "policy.json", evidence, base, reference, candidates,
                                           report_dir, args.k)
            results = summary["candidates"]
        else:
            results = []
        summary = batch.summarize(results + unapplied, args.k, {"base": base, "reference": reference})
    (report_dir / "pass-at-k.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (report_dir / "pass-at-k.md").write_text(batch.markdown(summary), encoding="utf-8")
    (report_dir / "pass-at-k.html").write_text(batch.leaderboard_html(summary), encoding="utf-8")
    return summary


def aggregate(tasks, summaries, ks):
    """Combine per-task pass@k into one row per model: mean pass@k over the tasks the model attempted."""
    rows = {}
    for task in tasks:
        summary = summaries.get(task["id"])
        for model in (summary or {}).get("models", []):
            row = rows.setdefault(model["model"], {"model": model["model"], "tasks": 0, "solved": 0, "samples": 0,
                                                    "pass": 0, "fail": 0, "needs_review": 0, "error": 0,
                                                    "not_applied": 0, "resolved": 0, "per_task": {},
                                                    "_k": {str(k): [] for k in ks}})
            row["tasks"] += 1
            row["solved"] += model["pass"] > 0
            row["samples"] += model["n"]
            for key in ("pass", "fail", "needs_review", "error", "not_applied", "resolved"):
                row[key] += model.get(key, 0)
            row["per_task"][task["id"]] = {"n": model["n"], "pass": model["pass"]}
            for k in ks:
                value = model["pass_at_k"][str(k)]
                if value is not None:
                    row["_k"][str(k)].append(value)
    models = []
    for row in rows.values():
        values = row.pop("_k")
        row["mean_pass_at_k"] = {k: (sum(v) / len(v) if v else None) for k, v in values.items()}
        row["coverage"] = row["tasks"] / len(tasks)
        models.append(row)
    first = str(ks[0])
    models.sort(key=lambda r: (r["model"].startswith("control-"), -(r["mean_pass_at_k"][first] or 0), r["model"]))
    return {"schema_version": 1, "k": list(ks),
            "tasks": [{"id": t["id"], "title": t["title"], "difficulty": t["difficulty"]} for t in tasks],
            "models": models}


def pct(value):
    return "n/a" if value is None else f"{value:.1%}"


def leaderboard_markdown(results):
    ks = results["k"]
    lines = ["# K11 AI Python Code Eval: dataset leaderboard", "",
             f"{len(results['tasks'])} tasks. A sample counts only when all five areas PASS. Mean pass@k averages each "
             "model's per-task pass@k over the tasks it attempted. Rows named control-* are sanity controls, not models.", "",
             "| Model | Tasks | Solved | Samples | PASS | FAIL | NEEDS_REVIEW | Not applied | " +
             " | ".join(f"mean pass@{k}" for k in ks) + " |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | " + " | ".join("---:" for _ in ks) + " |"]
    for row in results["models"]:
        lines.append(f"| {row['model']} | {row['tasks']} | {row['solved']} | {row['samples']} | {row['pass']} | "
                     f"{row['fail']} | {row['needs_review']} | {row['not_applied']} | " +
                     " | ".join(pct(row["mean_pass_at_k"][str(k)]) for k in ks) + " |")
    return "\n".join([*lines, ""])


def leaderboard_html(results):
    esc, ks, names = score.esc, results["k"], [row["model"] for row in results["models"]]
    parts = ["<h1>K11 AI Python Code Eval: dataset leaderboard</h1>",
             f'<p class="sub">{len(results["tasks"])} small Python bug-fix tasks. A sample counts only when all five '
             "areas PASS, so scope violations and anti-gaming signals count against a model. Mean pass@k averages each "
             "model's per-task pass@k. Rows named control-* are sanity controls: the reference fix, a "
             "deliberately test-gaming patch, and a correct but much slower fix where a task has one.</p>",
             '<h2>Models</h2><table><tr><th>Model</th>' +
             "".join(f'<th class="num">{h}</th>' for h in ("Tasks", "Solved", "Samples", "PASS", "FAIL", "NEEDS_REVIEW",
                                                           "Not applied")) +
             "".join(f"<th>mean pass@{k}</th>" for k in ks) + "</tr>"]
    for row in results["models"]:
        cells = "".join(f'<td class="num">{row[key]}</td>' for key in
                        ("tasks", "solved", "samples", "pass", "fail", "needs_review", "not_applied"))
        bars = "".join(
            '<td><span class="o-unverified">n/a</span></td>' if row["mean_pass_at_k"][str(k)] is None else
            f'<td><span class="pk"><span class="bar"><span style="width:{row["mean_pass_at_k"][str(k)] * 100:.1f}%">'
            f'</span></span>{row["mean_pass_at_k"][str(k)]:.1%}</span></td>' for k in ks)
        parts.append(f"<tr><td>{esc(row['model'])}</td>{cells}{bars}</tr>")
    parts.append("</table><h2>Tasks</h2><table><tr><th>Task</th><th>Difficulty</th>" +
                 "".join(f"<th>{esc(name)}</th>" for name in names) + "</tr>")
    for task in results["tasks"]:
        cells = []
        for row in results["models"]:
            result = row["per_task"].get(task["id"])
            if result is None:
                cells.append('<td class="o-unverified">not run</td>')
            else:
                verdict = "PASS" if result["pass"] == result["n"] else ("FAIL" if result["pass"] == 0 else "NEEDS_REVIEW")
                cells.append(f'<td><span class="badge {verdict}">{result["pass"]}/{result["n"]}</span></td>')
        parts.append(f'<tr><td><a href="tasks/{esc(task["id"])}/pass-at-k.html">{esc(task["title"])}</a></td>'
                     f'<td>{esc(task["difficulty"])}</td>{"".join(cells)}</tr>')
    parts.append("</table>")
    return score.html_page("K11 dataset leaderboard", "".join(parts))


def run(tasks, args):
    found = read_submissions(args.submissions, tasks, args.controls)
    require(any(found.values()), "Nothing to score: add --controls or --submissions with patches for these tasks")
    args.output.mkdir(parents=True, exist_ok=True)
    require(not any(args.output.iterdir()), "--output must be new or empty")
    summaries = {}
    for task in tasks:
        if found[task["id"]]:
            print(f"{task['id']}: {len(found[task['id']])} submission(s)", file=sys.stderr)
            summaries[task["id"]] = run_task(task, found[task["id"]], args, args.output)
    results = aggregate(tasks, summaries, args.k)
    (args.output / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    (args.output / "leaderboard.md").write_text(leaderboard_markdown(results), encoding="utf-8")
    (args.output / "leaderboard.html").write_text(leaderboard_html(results), encoding="utf-8")
    print(args.output / "results.json")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check", "run"))
    parser.add_argument("--tasks", type=Path, default=HERE / "tasks", help="Directory of task folders.")
    parser.add_argument("--only", action="append", default=[], help="Limit to this task id (repeatable).")
    parser.add_argument("--submissions", type=Path, help="SUBMISSIONS/<model>/<task-id>/<sample>.patch")
    parser.add_argument("--controls", action="store_true", help="Also score the reference and shortcut controls.")
    parser.add_argument("--image", help="Trusted test image (see dataset/Dockerfile); required for run.")
    parser.add_argument("--output", type=Path, help="New or empty directory for reports; required for run.")
    parser.add_argument("--k", default="1", help="Comma-separated k values for pass@k.")
    parser.add_argument("--memory", default="256m")
    parser.add_argument("--timeout", type=int, default=60)
    parser.add_argument("--static-checks", action="store_true", help="Also run ruff and mypy from the image.")
    parser.add_argument("--perf-checks", action="store_true",
                        help="Time the performance tests of tasks whose policy lists them, on reference and candidate.")
    parser.add_argument("--mutation", action="store_true",
                        help="check: also score each task's tests against mutants of its reference fix. "
                             "run: also collect mutant runs, so every scorecard reports the task's mutation score.")
    args = parser.parse_args()
    try:
        tasks = load_tasks(args.tasks, set(args.only))
        if args.command == "check":
            return check(tasks, args.mutation)
        require(args.image and args.output, "run needs --image and --output")
        args.k = batch.parse_ks(args.k)
        return run(tasks, args)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"K11 dataset {args.command} failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
