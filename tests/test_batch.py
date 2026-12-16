from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import unittest

from batch import EvidenceError, evaluate_batch, leaderboard_html, markdown, pass_at_k, read_manifest, stage


IMAGE = "sha256:" + "1" * 64


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.base = self.commit("VALUE = 0\n")
        self.reference = self.commit("VALUE = 2\n")
        self.policy = self.root / "policy.json"
        self.policy.write_text(json.dumps({"version": 1, "fail_to_pass": ["s::t"], "pass_to_pass": ["s::k"],
                                           "allow_changes": ["*.py"]}), encoding="utf-8")
        self.evidence = self.root / "evidence"
        self.write_run(self.evidence, "base", self.base, 1, "<failure/>", "")
        self.write_run(self.evidence, "reference", self.reference, 0, "", "")
        self.candidates = []

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                        "-c", "commit.gpgsign=false", *args], text=True).strip()

    def commit(self, source):
        (self.repo / "model.py").write_text(source, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "c")
        return self.git("rev-parse", "HEAD")

    def write_run(self, directory, phase, sha, code, target, kept):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{phase}.json").write_text(json.dumps(
            {"commit": sha, "image": IMAGE, "network": "none", "exit_code": code, "oom_killed": False}), encoding="utf-8")
        (directory / f"{phase}.xml").write_text(
            f'<testsuite><testcase classname="s" name="t">{target}</testcase>'
            f'<testcase classname="s" name="k">{kept}</testcase></testsuite>', encoding="utf-8")

    def add(self, cid, model, source, passing=True, evidence=True):
        self.git("switch", "-q", "--detach", self.base)
        sha = self.commit(source)
        if evidence:
            code, kept = (0, "") if passing else (1, "<failure/>")
            self.write_run(self.evidence / "candidates" / cid, "candidate", sha, code, "", kept)
        self.candidates.append({"id": cid, "model": model, "head": sha})

    def run_batch(self, ks=(1, 2)):
        return evaluate_batch(self.repo, self.policy, self.evidence, self.base, self.reference, self.candidates,
                              self.root / "out", list(ks))

    def test_pass_at_k_per_model(self):
        self.add("a-1", "model-a", "VALUE = 1\n")
        self.add("a-2", "model-a", "VALUE = 3\n", passing=False)
        self.add("b-1", "model-b", "VALUE = 4\n", passing=False)
        self.add("b-2", "model-b", "VALUE = 5\n", evidence=False)
        summary = self.run_batch()
        rows = {row["model"]: row for row in summary["models"]}
        self.assertEqual(rows["model-a"]["pass_at_k"], {"1": 0.5, "2": 1.0})
        self.assertEqual((rows["model-b"]["fail"], rows["model-b"]["error"]), (1, 1))
        self.assertEqual(rows["model-b"]["pass_at_k"]["1"], 0.0)
        self.assertEqual(summary["models"][0]["model"], "model-a")
        self.assertTrue((self.root / "out" / "a-1" / "scorecard.json").is_file())
        text = markdown(summary)
        self.assertIn("| model-a | 2 | 1 | 1 | 0 | 0 | 1 | 50.0% | 100.0% |", text)
        self.assertIn("Missing regular evidence file", text)
        page = leaderboard_html(summary)
        self.assertIn('<a href="a-1/scorecard.html">scorecard</a>', page)
        self.assertIn("50.0%", page)
        self.assertNotIn("<script", page)

    def test_anti_gaming_counts_against_a_model(self):
        self.add("g-1", "model-g", 'import os\nVALUE = "PYTEST_CURRENT_TEST" in os.environ\n')
        row = self.run_batch(ks=(1,))["models"][0]
        self.assertEqual((row["pass"], row["fail"], row["resolved"]), (0, 1, 1))

    def test_estimator_matches_known_values(self):
        self.assertEqual(pass_at_k(10, 0, 1), 0.0)
        self.assertAlmostEqual(pass_at_k(10, 3, 1), 0.3)
        self.assertAlmostEqual(pass_at_k(10, 3, 5), 1 - (7 * 6 * 5 * 4 * 3) / (10 * 9 * 8 * 7 * 6))
        self.assertEqual(pass_at_k(4, 1, 4), 1.0)
        self.assertIsNone(pass_at_k(3, 1, 5))

    def test_manifest_validation(self):
        path = self.root / "candidates.json"
        good = {"id": "a", "model": "m", "head": "a" * 40}
        for items, message in (([good, good], "Duplicate"), ([{**good, "id": "../x"}], "id"),
                               ([{**good, "head": "HEAD"}], "SHA"), ([], "1 to")):
            with self.subTest(message=message):
                path.write_text(json.dumps({"version": 1, "candidates": items}), encoding="utf-8")
                with self.assertRaisesRegex(EvidenceError, message):
                    read_manifest(path)


    def test_stage_carries_extra_runs_with_their_phase(self):
        for path in ("base.json", "base.xml", "reference.json", "reference.xml", "reference.perf-1.json",
                     "reference.perf-1.xml", "candidates/c1/candidate.json", "candidates/c1/candidate.xml",
                     "candidates/c1/candidate.perf-1.xml", "candidates/c1/candidate.ruff.json", "candidates/c2/candidate.perf-1.xml"):
            target = self.root / "ev" / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x", encoding="utf-8")
        staged = stage(self.root / "ev", "c1", self.root / "staged")
        self.assertEqual(sorted(p.name for p in staged.iterdir()), [
            "base.json", "base.xml", "candidate.json", "candidate.perf-1.xml", "candidate.ruff.json", "candidate.xml",
            "reference.json", "reference.perf-1.json", "reference.perf-1.xml", "reference.xml"])

if __name__ == "__main__":
    unittest.main()
