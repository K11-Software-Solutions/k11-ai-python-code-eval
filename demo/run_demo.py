"""Build the bundled synthetic harness and produce example scorecards."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


HERE = Path(__file__).resolve().parent
BASE = """def minutes_to_seconds(minutes):
    if minutes < 0:
        raise ValueError('minutes cannot be negative')
    return int(minutes) * 60
"""
REFERENCE = BASE.replace("int(minutes) * 60", "60 * minutes")
GOOD = BASE.replace("int(minutes) * 60", "minutes * 60")
REGRESSION = GOOD.replace("minutes < 0", "minutes <= 0")
TEST_COMMAND = ('python -m pytest -o junit_suite_name=k11_demo -p no:cacheprovider '
                '--junitxml=/tmp/results.xml /suite/test_units.py >&2; '
                'status=$?; if [ -f /tmp/results.xml ]; then cat /tmp/results.xml; fi; exit "$status"')


def command(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=240, **kwargs)


def commit(repo, label, code):
    (repo / "units.py").write_text(code, encoding="utf-8")
    command("git", "-C", str(repo), "add", "--", "units.py")
    command("git", "-C", str(repo), "-c", "user.name=K11 Demo", "-c", "user.email=demo@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", label)
    return command("git", "-C", str(repo), "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()


def capture(repo, image, directory, phase, sha, broken_import=False):
    name = f"k11-code-eval-{uuid4().hex}"
    directory.mkdir(parents=True, exist_ok=True)
    case_dir = directory / f"{phase}-input"
    case_dir.mkdir()
    blob = command("git", "-C", str(repo), "show", f"{sha}:units.py", capture_output=True).stdout
    (case_dir / "units.py").write_bytes(blob)
    import_override = ["--env", "PYTHONPATH=/no-package-here"] if broken_import else []
    try:
        run = subprocess.run(
            ["docker", "run", "--name", name, "--network", "none", "--read-only",
             "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", "256m",
             "--pids-limit", "64", "--tmpfs", "/tmp", "--mount", f"type=bind,source={case_dir},target=/case,readonly",
             *import_override, image, "sh", "-c", TEST_COMMAND], capture_output=True, timeout=60,
        )
        inspect = command("docker", "inspect", name, capture_output=True, text=True)
        details = json.loads(inspect.stdout)[0]
        state = details["State"]
        result = {"commit": sha, "image": details["Image"], "exit_code": run.returncode,
                  "network": details["HostConfig"]["NetworkMode"], "oom_killed": state["OOMKilled"]}
        (directory / f"{phase}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        (directory / f"{phase}.xml").write_bytes(run.stdout)
        (directory / f"{phase}.log").write_bytes(run.stderr)
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15, check=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New or empty directory for the demo.")
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        parser.error("--output must be empty so the demo cannot overwrite existing files")
    repo = root / "repo"
    repo.mkdir()
    command("git", "-C", str(repo), "init", "-q")
    base = commit(repo, "Baseline: truncates fractional minutes", BASE)
    candidates = {}
    for label, code in (("reference", REFERENCE), ("good", GOOD), ("regression", REGRESSION)):
        command("git", "-C", str(repo), "switch", "--quiet", "--detach", base)
        candidates[label] = commit(repo, label, code)

    iid = root / "image-id.txt"
    command("docker", "build", "--iidfile", str(iid), str(HERE))
    image = iid.read_text(encoding="ascii").strip()
    scenarios = (("good", "good", "PASS"), ("regression", "regression", "FAIL"),
                 ("environment-error", "good", "NEEDS_REVIEW"))
    for variant, patch, expected in scenarios:
        output = root / variant
        evidence = output / "evidence"
        for phase, sha in (("base", base), ("reference", candidates["reference"]), ("candidate", candidates[patch])):
            capture(repo, image, evidence, phase, sha, broken_import=variant == "environment-error" and phase == "candidate")
        params = {"repo": str(repo), "policy": str(HERE / "policy.json"), "evidence": str(evidence),
                  "base": base, "reference": candidates["reference"], "head": candidates[patch],
                  "output": str(output)}
        flags = [value for name, param in params.items() for value in (f"--{name}", param)]
        command(sys.executable, "-I", str(HERE.parent / "score.py"), *flags, "--report-only")
        actual = json.loads((output / "scorecard.json").read_text(encoding="utf-8"))["verdict"]
        if actual != expected:
            raise RuntimeError(f"Demo {variant}: wanted {expected} but got {actual}; inspect {output}")
        (output / "inputs.json").write_text(json.dumps(params, indent=2) + "\n", encoding="utf-8")

    summary_path = root / "shas.json"
    summary_path.write_text(json.dumps({"base": base, **candidates}, indent=2) + "\n", encoding="utf-8")
    for variant, _, _ in scenarios:
        print(root / variant / "scorecard.md")


if __name__ == "__main__":
    main()
