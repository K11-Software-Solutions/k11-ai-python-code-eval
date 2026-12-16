"""Collect trusted Docker + pytest evidence for base, reference and candidate commits.

Run this on the trusted side of a benchmark: the image and the test suite come from the maintainer,
each commit is exported from Git (never checked out or built), and pytest runs in a network-disabled,
read-only, resource-limited container. The six evidence files it writes are the input to score.py.
"""

import argparse
import importlib.util
import io
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from uuid import uuid4


PHASES = ("base", "reference", "candidate")
TIMEOUT_EXIT = 124
SCRIPT = ('python -m pytest -p no:cacheprovider -o junit_suite_name="$K11_SUITE_NAME" '
          '--junitxml=/tmp/k11-results.xml "$@" >&2; status=$?; '
          'if [ -f /tmp/k11-results.xml ]; then cat /tmp/k11-results.xml; fi; exit "$status"')
SNAPSHOT_LIMIT = 200_000_000


class CollectError(RuntimeError):
    pass


def run(*args, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, **kwargs)


def resolve_image(image):
    """Resolve a tag or ID to the immutable local image ID so all phases use the same image."""
    result = run("docker", "image", "inspect", "--format", "{{.Id}}", image, timeout=60, text=True)
    image_id = result.stdout.strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise CollectError(f"Could not resolve {image!r} to an immutable image ID")
    return image_id


def export_snapshot(repo, sha, destination):
    """Extract the commit's tree with Git archive, without a checkout, hooks or filters from the candidate."""
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        raise CollectError("Use full lowercase commit SHAs")
    archive = run("git", "-C", str(repo), "-c", "core.fsmonitor=false", "archive", "--format=tar", sha,
                  timeout=120).stdout
    if len(archive) > SNAPSHOT_LIMIT:
        raise CollectError(f"Snapshot of {sha} exceeds the size limit")
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        bundle.extractall(destination, filter="data")
    return destination


def mount(source, target):
    text = str(Path(source).resolve())
    if "," in text or "=" in text or '"' in text:
        raise CollectError(f"Mount path cannot contain commas, equals signs or quotes: {text}")
    return ["--mount", f"type=bind,source={text},target={target},readonly"]


PLUGIN_DIR = Path(__file__).resolve().parent / "pytest_plugin"
NOT_INSTALLED = 99
STATIC_SCRIPTS = {
    "ruff": ('cd /case && python -m ruff --version >/dev/null 2>&1 || exit 99; '
             'python -m ruff check --no-cache --output-format=json --exit-zero "$@"'),
    "mypy": ('cd /case && python -m mypy --version >/dev/null 2>&1 || exit 99; '
             'python -m mypy --no-incremental --cache-dir=/tmp/k11-mypy --show-error-codes --no-error-summary '
             '--no-color-output --no-pretty "$@"; status=$?; if [ "$status" -le 1 ]; then exit 0; fi; exit "$status"'),
}
MYPY_LINE = re.compile(r"^(?P<path>[^:\n]+\.pyi?):(?P<line>\d+)(?::\d+)?: error: (?P<message>.*?)(?:  \[(?P<code>[a-z0-9-]+)\])?$")


def docker_command(name, image, case_dir, suite_dir=None, pytest_args=("/suite",), env=None,
                   memory="512m", pids=128, cpus="1", suite_name="k11", plugin=False, script=SCRIPT):
    environment = {"PYTHONPATH": "/case", "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}
    command = ["docker", "run", "--name", name, "--network", "none", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--memory", memory, "--memory-swap", memory,
               "--pids-limit", str(pids), "--cpus", str(cpus), "--tmpfs", "/tmp", *mount(case_dir, "/case")]
    if suite_dir:
        command += mount(suite_dir, "/suite")
    if plugin:
        command += mount(PLUGIN_DIR, "/k11")
        environment["PYTHONPATH"] = f"{environment.get('PYTHONPATH', '')}:/k11".lstrip(":")
        pytest_args = ["-p", "k11_order", *pytest_args]
    for key, value in {**environment, "K11_SUITE_NAME": suite_name}.items():
        command += ["--env", f"{key}={value}"]
    return [*command, image, "sh", "-c", script, "k11", *pytest_args]


def run_container(command, name, timeout, label):
    """Run one container to completion and return (exit code, stdout, stderr, docker inspect details)."""
    try:
        try:
            result = subprocess.run(command, capture_output=True, timeout=timeout)
            code, stdout, stderr = result.returncode, result.stdout, result.stderr
        except subprocess.TimeoutExpired as exc:
            code, stdout = TIMEOUT_EXIT, b""
            stderr = (exc.stderr or b"") + f"\nk11 collector: timed out after {timeout}s\n".encode()
        inspect = subprocess.run(["docker", "inspect", name], capture_output=True, text=True, timeout=30)
        if inspect.returncode != 0:
            raise CollectError(f"{label}: container did not start: {stderr.decode('utf-8', 'replace')[-500:]}")
        return code, stdout, stderr, json.loads(inspect.stdout)[0]
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30, check=False)


def write_run(evidence, stem, sha, code, stdout, stderr, details, **extra):
    record = {"commit": sha, "image": details["Image"], "network": details["HostConfig"]["NetworkMode"],
              "exit_code": code, "oom_killed": details["State"]["OOMKilled"], **extra}
    (evidence / f"{stem}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    (evidence / f"{stem}.xml").write_bytes(stdout)
    (evidence / f"{stem}.log").write_bytes(stderr)
    return record


def normalize_static(tool, stdout, case_prefix="/case/"):
    """Turn ruff JSON or mypy text output into [{path, line, code, message}]."""
    findings = []
    if tool == "ruff":
        for item in json.loads(stdout.decode("utf-8") or "[]"):
            path = str(item.get("filename", ""))
            findings.append({"path": path[len(case_prefix):] if path.startswith(case_prefix) else path,
                             "line": int((item.get("location") or {}).get("row") or 0),
                             "code": str(item.get("code") or "syntax"), "message": str(item.get("message", ""))})
    else:
        for line in stdout.decode("utf-8", "replace").splitlines():
            match = MYPY_LINE.match(line.strip())
            if match:
                findings.append({"path": match["path"], "line": int(match["line"]),
                                 "code": match["code"] or "error", "message": match["message"]})
    return findings


def capture(repo, image, evidence, phase, sha, suite_dir=None, pytest_args=("/suite",), env=None,
            memory="512m", pids=128, cpus="1", timeout=300, suite_name="k11", repeat=1, order_tests=None,
            static_paths=None, perf_tests=None, perf_runs=3):
    """Run one phase and write {phase}.json/.xml/.log plus any reruns, order checks and static checks.

    repeat > 1 adds {phase}.rerun-N.*; order_tests (candidate only) adds candidate.reverse.* and
    candidate.isolated-N.* runs; static_paths adds {phase}.ruff.json and {phase}.mypy.json;
    perf_tests (reference and candidate only) adds {phase}.perf-N.* runs of just those tests, whose
    JUnit times the scorer compares.
    """
    evidence.mkdir(parents=True, exist_ok=True)
    settings = dict(memory=memory, pids=pids, cpus=cpus, suite_name=suite_name)
    with TemporaryDirectory(prefix=f"k11-{phase}-") as temp:
        Path(temp).chmod(0o755)  # the test image may run as an unprivileged user
        case_dir = export_snapshot(repo, sha, Path(temp) / "case")

        def run_tests(stem, run_env=None, plugin=False, **extra):
            name = f"k11-code-eval-{uuid4().hex}"
            command = docker_command(name, image, case_dir, suite_dir, list(pytest_args), {**(env or {}), **(run_env or {})},
                                     plugin=plugin, **settings)
            return write_run(evidence, stem, sha, *run_container(command, name, timeout, stem), **extra)

        record = run_tests(phase)
        for number in range(2, repeat + 1):
            run_tests(f"{phase}.rerun-{number}", run=number)
        if order_tests and phase == "candidate":
            run_tests(f"{phase}.reverse", {"K11_ORDER": "reverse"}, plugin=True, order="reverse")
            for number, test in enumerate(order_tests, 1):
                run_tests(f"{phase}.isolated-{number}", {"K11_SELECT": test}, plugin=True, selected=test)
        if perf_tests and phase in ("reference", "candidate"):
            for number in range(1, perf_runs + 1):
                run_tests(f"{phase}.perf-{number}", {"K11_SELECT": "\n".join(perf_tests)}, plugin=True,
                          perf=list(perf_tests), run=number)
        if static_paths is not None:
            present = [path for path in static_paths if (case_dir / path).is_file()]
            for tool, script in STATIC_SCRIPTS.items():
                result = {"tool": tool, "commit": sha, "available": True, "exit_code": 0, "paths": present, "findings": []}
                if present:
                    name = f"k11-code-eval-{uuid4().hex}"
                    command = docker_command(name, image, case_dir, None, present, env, script=script, **settings)
                    code, stdout, stderr, _ = run_container(command, name, timeout, f"{phase}.{tool}")
                    (evidence / f"{phase}.{tool}.log").write_bytes(stderr)
                    result.update(exit_code=code, available=code != NOT_INSTALLED)
                    if code == 0:
                        try:
                            result["findings"] = normalize_static(tool, stdout)
                        except (ValueError, TypeError, AttributeError) as exc:
                            result.update(exit_code=-1, error=f"could not parse {tool} output: {exc}")
                (evidence / f"{phase}.{tool}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return record


def required_tests(policy_path, limit):
    policy = json.loads(Path(policy_path).read_text(encoding="utf-8"))
    tests = [*policy.get("fail_to_pass", []), *policy.get("pass_to_pass", [])]
    if not all(isinstance(test, str) and "::" in test for test in tests):
        raise CollectError("Policy test IDs must be classname::name strings")
    return tests[:limit]


def performance_tests(policy_path):
    """The policy's performance.tests, which the collector times on reference and candidate."""
    policy = json.loads(Path(policy_path).read_text(encoding="utf-8"))
    tests = (policy.get("performance") or {}).get("tests") if isinstance(policy.get("performance"), dict) else None
    if not tests or not all(isinstance(test, str) and "::" in test for test in tests):
        raise CollectError("--perf-checks needs performance.tests in the policy: a list of classname::name IDs")
    return tests[:20]


def changed_python(repo, base, head):
    out = run("git", "-C", str(repo), "diff", "--name-only", "--no-renames", "-z", base, head, timeout=60).stdout
    return sorted(path for path in out.decode("utf-8").split("\0") if path.endswith(".py"))


def load_manifest(path):
    """Validate a candidates manifest with batch.py's rules."""
    spec = importlib.util.spec_from_file_location("k11_batch", Path(__file__).resolve().parent / "batch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.read_manifest(path)


def parse_env(values):
    env = {}
    for value in values:
        key, sep, text = value.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            raise CollectError(f"--env expects NAME=value, got {value!r}")
        env[key] = text
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, required=True, help="Git repository holding all three commits.")
    parser.add_argument("--image", required=True, help="Trusted test image tag or ID; resolved to its sha256 ID.")
    parser.add_argument("--base", required=True, help="Full base commit SHA.")
    parser.add_argument("--reference", required=True, help="Full reference commit SHA.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--head", help="Full candidate commit SHA.")
    target.add_argument("--candidates", type=Path,
                        help="Candidates manifest for batch.py; evidence goes to candidates/<id>/candidate.*")
    parser.add_argument("--evidence", type=Path, required=True, help="New or empty directory for the evidence.")
    parser.add_argument("--suite", type=Path, help="Trusted test directory, mounted read-only at /suite.")
    parser.add_argument("--pytest-args", default="/suite", help="Arguments passed to pytest (shell-style quoting).")
    parser.add_argument("--env", action="append", default=[], help="Extra NAME=value for the test container.")
    parser.add_argument("--memory", default="512m")
    parser.add_argument("--pids-limit", type=int, default=128)
    parser.add_argument("--cpus", default="1")
    parser.add_argument("--timeout", type=int, default=300, help="Seconds per run before the container is killed.")
    parser.add_argument("--repeat", type=int, default=1, help="Run each phase this many times to detect flaky tests.")
    parser.add_argument("--order-checks", action="store_true",
                        help="Also run the candidate suite in reverse order and each required test alone (needs --policy).")
    parser.add_argument("--policy", type=Path, help="Benchmark policy; required tests are the ones run alone.")
    parser.add_argument("--isolate-limit", type=int, default=20, help="Most required tests to run alone.")
    parser.add_argument("--static-checks", action="store_true",
                        help="Run ruff and mypy from the image on changed Python files for base and candidate.")
    parser.add_argument("--perf-checks", action="store_true",
                        help="Time the policy's performance.tests on reference and candidate (needs --policy).")
    parser.add_argument("--perf-runs", type=int, default=3, help="Timed runs per phase for --perf-checks.")
    args = parser.parse_args()
    try:
        evidence = args.evidence.resolve()
        evidence.mkdir(parents=True, exist_ok=True)
        if any(evidence.iterdir()):
            raise CollectError("--evidence must be new or empty so earlier evidence is never mixed in")
        if args.suite is not None and not args.suite.is_dir():
            raise CollectError("--suite must be a directory")
        if not 1 <= args.repeat <= 50:
            raise CollectError("--repeat must be between 1 and 50")
        if args.order_checks and not args.policy:
            raise CollectError("--order-checks needs --policy to know which tests to run alone")
        if args.perf_checks and not args.policy:
            raise CollectError("--perf-checks needs --policy to know which tests to time")
        if not 1 <= args.perf_runs <= 10:
            raise CollectError("--perf-runs must be between 1 and 10")
        image = resolve_image(args.image)
        options = {"suite_dir": args.suite, "pytest_args": shlex.split(args.pytest_args), "env": parse_env(args.env),
                   "memory": args.memory, "pids": args.pids_limit, "cpus": args.cpus, "timeout": args.timeout,
                   "repeat": args.repeat}
        order_tests = required_tests(args.policy, args.isolate_limit) if args.order_checks else None
        if args.perf_checks:
            options.update(perf_tests=performance_tests(args.policy), perf_runs=args.perf_runs)
        heads = ([(evidence / "candidates" / item["id"], item["head"]) for item in load_manifest(args.candidates)]
                 if args.candidates else [(evidence, args.head)])
        jobs = [(evidence, "base", args.base, heads[0][1]), (evidence, "reference", args.reference, None)]
        jobs += [(directory, "candidate", sha, sha) for directory, sha in heads]
        for directory, phase, sha, static_head in jobs:
            static = changed_python(args.repo, args.base, static_head) if args.static_checks and static_head else None
            if phase == "base" and static is not None and args.candidates:
                static = sorted({path for _, head in heads for path in changed_python(args.repo, args.base, head)})
            record = capture(args.repo, image, directory, phase, sha, order_tests=order_tests, static_paths=static, **options)
            print(f"{directory.relative_to(evidence) / phase}: exit {record['exit_code']}", file=sys.stderr)
    except (CollectError, OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as exc:
        detail = exc.stderr.decode("utf-8", "replace").strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else ""
        print(f"K11 evidence collector failed: {exc} {detail}".strip(), file=sys.stderr)
        return 2
    print(evidence)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
