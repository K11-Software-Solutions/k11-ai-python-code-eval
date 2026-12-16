"""Regenerate samples/ from a finished demo run (python demo/run_demo.py --output DIR).

Copies each demo scenario's scorecards and adds a patch-did-not-apply sample made with the collector's
--candidate-patch option, so every sample comes from a real Docker run of the current scorer.
"""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys


HERE = Path(__file__).resolve().parent
SCENARIOS = ("good", "regression", "environment-error", "hallucinated-api", "partial-fix")
FILES = ("scorecard.md", "scorecard.html", "scorecard.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", type=Path, required=True, help="Output directory of demo/run_demo.py.")
    parser.add_argument("--samples", type=Path, default=HERE.parent / "samples")
    args = parser.parse_args()
    demo, samples = args.demo.resolve(), args.samples.resolve()
    shas = json.loads((demo / "shas.json").read_text(encoding="utf-8"))
    repo, image = demo / "repo", (demo / "image-id.txt").read_text(encoding="ascii").strip()
    for name in SCENARIOS:
        target = samples / name
        target.mkdir(parents=True, exist_ok=True)
        for file in FILES:
            shutil.copyfile(demo / name / file, target / file)
    good = subprocess.run(["git", "-C", str(repo), "diff", shas["base"], shas["good"]], check=True, capture_output=True,
                          text=True).stdout
    broken = demo / "broken.patch"
    broken.write_text(good.replace("int(minutes) * 60", "int(minutes) * 61"), encoding="utf-8")
    evidence, output = demo / "patch-did-not-apply" / "evidence", demo / "patch-did-not-apply"
    subprocess.run([sys.executable, "-I", str(HERE.parent / "collect.py"), "--repo", str(repo), "--image", image,
                    "--base", shas["base"], "--reference", shas["reference"], "--candidate-patch", str(broken),
                    "--evidence", str(evidence), "--test-args", "/suite/test_units.py", "--memory", "256m",
                    "--timeout", "60"], check=True)
    subprocess.run([sys.executable, "-I", str(HERE.parent / "score.py"), "--repo", str(repo),
                    "--policy", str(HERE / "policy.json"), "--evidence", str(evidence), "--base", shas["base"],
                    "--reference", shas["reference"], "--output", str(output), "--report-only"], check=True)
    target = samples / "patch-did-not-apply"
    target.mkdir(parents=True, exist_ok=True)
    for file in FILES:
        shutil.copyfile(output / file, target / file)
    print(samples)


if __name__ == "__main__":
    main()
