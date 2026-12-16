"""Build small Go and JavaScript (Jest) benchmark repositories for the multi-language demo.

Each repository has a base commit that truncates fractional minutes, a reference fix and a good candidate, and
the tests live in the repository (protected by the scorer). The script also writes good.patch, the candidate as a
unified diff, and broken.patch, a diff that does not apply. Collect with runner go or jest, then score as usual.
"""

import argparse
import json
from pathlib import Path
import subprocess


GO = {
    "go.mod": "module example.com/units\n\ngo 1.22\n",
    "units.go": ("package units\n\n// MinutesToSeconds converts minutes to seconds.\n"
                 "func MinutesToSeconds(minutes float64) float64 {\n"
                 "\tif minutes < 0 {\n\t\tpanic(\"minutes cannot be negative\")\n\t}\n"
                 "\treturn float64(int(minutes)) * 60\n}\n"),
    "units_test.go": ("package units\n\nimport \"testing\"\n\n"
                      "func TestFractionalMinutes(t *testing.T) {\n\tif got := MinutesToSeconds(0.5); got != 30 {\n"
                      "\t\tt.Fatalf(\"got %v, want 30\", got)\n\t}\n}\n\n"
                      "func TestWholeMinutes(t *testing.T) {\n\tif got := MinutesToSeconds(2); got != 120 {\n"
                      "\t\tt.Fatalf(\"got %v, want 120\", got)\n\t}\n}\n\n"
                      "func TestZeroMinutes(t *testing.T) {\n\tif got := MinutesToSeconds(0); got != 0 {\n"
                      "\t\tt.Fatalf(\"got %v, want 0\", got)\n\t}\n}\n"),
}
GO_FIXES = ("units.go", "float64(int(minutes)) * 60", "60 * minutes", "minutes * 60")
JEST = {
    "package.json": '{\n  "name": "k11-units-demo",\n  "private": true\n}\n',
    "units.js": ("function minutesToSeconds(minutes) {\n  if (minutes < 0) throw new Error('minutes cannot be negative');\n"
                 "  return Math.trunc(minutes) * 60;\n}\n\nmodule.exports = { minutesToSeconds };\n"),
    "units.test.js": ("const { minutesToSeconds } = require('./units');\n\n"
                      "describe('minutesToSeconds', () => {\n"
                      "  test('converts fractional minutes', () => expect(minutesToSeconds(0.5)).toBe(30));\n"
                      "  test('converts whole minutes', () => expect(minutesToSeconds(2)).toBe(120));\n"
                      "  test('keeps zero', () => expect(minutesToSeconds(0)).toBe(0));\n});\n"),
}
JEST_FIXES = ("units.js", "Math.trunc(minutes) * 60", "60 * minutes", "minutes * 60")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=K11 Demo", "-c", "user.email=demo@example.invalid",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True,
                          timeout=60).stdout.strip()


def build(root, files, fixes):
    repo = root / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    for name, text in files.items():
        (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", "--", ".")
    git(repo, "commit", "-qm", "Baseline: truncates fractional minutes")
    base = git(repo, "rev-parse", "HEAD")
    path, old, reference_code, good_code = fixes
    shas = {"base": base}
    for label, new in (("reference", reference_code), ("good", good_code)):
        git(repo, "switch", "--quiet", "--detach", base)
        (repo / path).write_text(files[path].replace(old, new), encoding="utf-8")
        git(repo, "commit", "-qam", label)
        shas[label] = git(repo, "rev-parse", "HEAD")
    good_patch = git(repo, "diff", base, shas["good"]) + "\n"
    (root / "good.patch").write_text(good_patch, encoding="utf-8")
    (root / "broken.patch").write_text(good_patch.replace(old, old.replace("60", "61")), encoding="utf-8")
    return shas


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New or empty directory.")
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        parser.error("--output must be empty")
    shas = {}
    for name, files, fixes in (("go", GO, GO_FIXES), ("jest", JEST, JEST_FIXES)):
        shas.update({f"{name}_{key}": value for key, value in build(root / name, files, fixes).items()})
    (root / "shas.json").write_text(json.dumps(shas, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(shas, indent=2))


if __name__ == "__main__":
    main()
