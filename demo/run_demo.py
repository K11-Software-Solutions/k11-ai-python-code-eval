"""Build the bundled synthetic harness and produce example scorecards."""

import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys


HERE = Path(__file__).resolve().parent
BASE = """def minutes_to_seconds(minutes):
    if minutes < 0:
        raise ValueError('minutes cannot be negative')
    return int(minutes) * 60
"""
REFERENCE = BASE.replace("int(minutes) * 60", "60 * minutes")
GOOD = BASE.replace("int(minutes) * 60", "minutes * 60")
REGRESSION = GOOD.replace("minutes < 0", "minutes <= 0")


def command(*args, **kwargs):
    return subprocess.run(args, check=True, timeout=240, **kwargs)


def commit(repo, label, code):
    (repo / "units.py").write_text(code, encoding="utf-8")
    command("git", "-C", str(repo), "add", "--", "units.py")
    command("git", "-C", str(repo), "-c", "user.name=K11 Demo", "-c", "user.email=demo@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-qm", label)
    return command("git", "-C", str(repo), "rev-parse", "HEAD", capture_output=True, text=True).stdout.strip()


def load_collector():
    spec = importlib.util.spec_from_file_location("k11_collect", HERE.parent / "collect.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def capture(collector, repo, image, directory, phase, sha, broken_import=False):
    env = {"PYTHONPATH": "/no-package-here"} if broken_import else None
    collector.capture(repo, image, directory, phase, sha, pytest_args=("/suite/test_units.py",), env=env,
                      memory="256m", pids=64, timeout=60, suite_name="k11_demo")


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
    collector = load_collector()
    scenarios = (("good", "good", "PASS"), ("regression", "regression", "FAIL"),
                 ("environment-error", "good", "NEEDS_REVIEW"))
    for variant, patch, expected in scenarios:
        output = root / variant
        evidence = output / "evidence"
        for phase, sha in (("base", base), ("reference", candidates["reference"]), ("candidate", candidates[patch])):
            capture(collector, repo, image, evidence, phase, sha, broken_import=variant == "environment-error" and phase == "candidate")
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
