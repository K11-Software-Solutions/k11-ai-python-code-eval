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


def docker_command(name, image, case_dir, suite_dir=None, pytest_args=("/suite",), env=None,
                   memory="512m", pids=128, cpus="1", suite_name="k11"):
    environment = {"PYTHONPATH": "/case", "PYTHONDONTWRITEBYTECODE": "1", **(env or {})}
    command = ["docker", "run", "--name", name, "--network", "none", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges", "--memory", memory, "--memory-swap", memory,
               "--pids-limit", str(pids), "--cpus", str(cpus), "--tmpfs", "/tmp", *mount(case_dir, "/case")]
    if suite_dir:
        command += mount(suite_dir, "/suite")
    for key, value in {**environment, "K11_SUITE_NAME": suite_name}.items():
        command += ["--env", f"{key}={value}"]
    return [*command, image, "sh", "-c", SCRIPT, "k11", *pytest_args]


def capture(repo, image, evidence, phase, sha, suite_dir=None, pytest_args=("/suite",), env=None,
            memory="512m", pids=128, cpus="1", timeout=300, suite_name="k11"):
    """Run one phase and write {phase}.json, {phase}.xml and {phase}.log into the evidence directory."""
    name = f"k11-code-eval-{uuid4().hex}"
    evidence.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=f"k11-{phase}-") as temp:
        Path(temp).chmod(0o755)  # the test image may run as an unprivileged user
        case_dir = export_snapshot(repo, sha, Path(temp) / "case")
        command = docker_command(name, image, case_dir, suite_dir, pytest_args, env, memory, pids, cpus, suite_name)
        try:
            try:
                result = subprocess.run(command, capture_output=True, timeout=timeout)
                code, stdout, stderr = result.returncode, result.stdout, result.stderr
            except subprocess.TimeoutExpired as exc:
                code, stdout = TIMEOUT_EXIT, b""
                stderr = (exc.stderr or b"") + f"\nk11 collector: timed out after {timeout}s\n".encode()
            inspect = subprocess.run(["docker", "inspect", name], capture_output=True, text=True, timeout=30)
            if inspect.returncode != 0:
                raise CollectError(f"{phase}: container did not start: {stderr.decode('utf-8', 'replace')[-500:]}")
            details = json.loads(inspect.stdout)[0]
        finally:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30, check=False)
    record = {"commit": sha, "image": details["Image"], "network": details["HostConfig"]["NetworkMode"],
              "exit_code": code, "oom_killed": details["State"]["OOMKilled"]}
    (evidence / f"{phase}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    (evidence / f"{phase}.xml").write_bytes(stdout)
    (evidence / f"{phase}.log").write_bytes(stderr)
    return record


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
    parser.add_argument("--timeout", type=int, default=300, help="Seconds per phase before the container is killed.")
    args = parser.parse_args()
    try:
        evidence = args.evidence.resolve()
        evidence.mkdir(parents=True, exist_ok=True)
        if any(evidence.iterdir()):
            raise CollectError("--evidence must be new or empty so earlier evidence is never mixed in")
        if args.suite is not None and not args.suite.is_dir():
            raise CollectError("--suite must be a directory")
        image = resolve_image(args.image)
        options = {"suite_dir": args.suite, "pytest_args": shlex.split(args.pytest_args), "env": parse_env(args.env),
                   "memory": args.memory, "pids": args.pids_limit, "cpus": args.cpus, "timeout": args.timeout}
        jobs = [(evidence, "base", args.base), (evidence, "reference", args.reference)]
        if args.candidates:
            jobs += [(evidence / "candidates" / item["id"], "candidate", item["head"])
                     for item in load_manifest(args.candidates)]
        else:
            jobs.append((evidence, "candidate", args.head))
        for directory, phase, sha in jobs:
            record = capture(args.repo, image, directory, phase, sha, **options)
            print(f"{directory.relative_to(evidence) / phase}: exit {record['exit_code']}", file=sys.stderr)
    except (CollectError, OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as exc:
        detail = exc.stderr.decode("utf-8", "replace").strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else ""
        print(f"K11 evidence collector failed: {exc} {detail}".strip(), file=sys.stderr)
        return 2
    print(evidence)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
