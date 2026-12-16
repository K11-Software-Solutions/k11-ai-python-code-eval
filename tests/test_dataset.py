from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
import importlib.util
import json
import unittest


ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("k11_dataset", ROOT / "dataset" / "k11_dataset.py")
dataset = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dataset)

try:
    import pytest  # noqa: F401
    HAVE_PYTEST = True
except ImportError:
    HAVE_PYTEST = False


class DatasetTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tasks = dataset.load_tasks(ROOT / "dataset" / "tasks")

    def test_bundled_tasks_are_valid(self):
        self.assertGreaterEqual(len(self.tasks), 10)
        for task in self.tasks:
            self.assertTrue(task["fail_to_pass"], task["id"])
            self.assertTrue((task["dir"] / "controls" / "shortcut.patch").is_file(), task["id"])

    def test_reference_applies_and_commits(self):
        base, reference = dataset.build_repo(self.tasks[0], self.root / "repo")
        self.assertNotEqual(base, reference)
        changed = dataset.git(self.root / "repo", "diff", "--name-only", base, reference).stdout.split()
        self.assertEqual(changed, [self.tasks[0]["module"]])

    @unittest.skipUnless(HAVE_PYTEST, "pytest is not installed")
    def test_local_check_holds_for_every_task(self):
        self.assertEqual(dataset.check(self.tasks), 0)

    def write_submission(self, model, task, name, text):
        path = self.root / "subs" / model / task / f"{name}.patch"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    @unittest.skipUnless(HAVE_PYTEST, "pytest is not installed")
    def test_mutation_score_finds_weak_tests(self):
        task = next(task for task in self.tasks if task["id"] == "inclusive-range")
        policy = json.loads((task["dir"] / "policy.json").read_text())
        summary, problem = dataset.mutation_score(task, policy)
        self.assertEqual((summary["killed"], summary["survived"], problem), (3, 0, None))
        weak = dict(task, dir=self.root / "weak")
        import shutil
        shutil.copytree(task["dir"], weak["dir"])
        tests = weak["dir"] / "tests" / "test_ranges.py"
        tests.write_text(tests.read_text().replace("assert in_range(1, 1, 5)", "assert True"))
        summary, problem = dataset.mutation_score(weak, policy)
        self.assertEqual(summary["survived"], 1)
        self.assertIn("below 80%", problem)

    def test_submissions_layout_and_controls(self):
        task = self.tasks[0]["id"]
        self.write_submission("model-a", task, "1", "x")
        self.write_submission("model-a", "unknown-task", "1", "x")
        found = dataset.read_submissions(self.root / "subs", self.tasks, controls=True)
        models = [model for model, _, _ in found[task]]
        self.assertEqual(models, ["control-reference", "control-shortcut", "model-a"])
        self.write_submission("control-reference", task, "1", "x")
        with self.assertRaises(ValueError):
            dataset.read_submissions(self.root / "subs", self.tasks, controls=False)

    def test_candidate_ids_are_unique_and_valid(self):
        used = set()
        first = dataset.candidate_id("m" * 80, "1", used)
        second = dataset.candidate_id("m" * 80, "1", used)
        self.assertNotEqual(first, second)
        self.assertTrue(all(len(value) <= 64 for value in used))

    def test_patch_that_does_not_apply_counts_as_fail(self):
        task = self.tasks[0]
        bad = self.write_submission("model-a", task["id"], "1", "--- a/nope.py\n+++ b/nope.py\n@@ -1 +1 @@\n-x\n+y\n")
        args = Namespace(k=[1], image="unused", memory="256m", timeout=60, static_checks=False, perf_checks=False)
        summary = dataset.run_task(task, [("model-a", "1", bad)], args, self.root / "out")
        row = summary["models"][0]
        self.assertEqual((row["n"], row["pass"], row["fail"], row["not_applied"]), (1, 0, 1, 1))
        self.assertEqual(summary["candidates"][0]["error_class"], "patch_did_not_apply")
        self.assertTrue((self.root / "out" / "tasks" / task["id"] / "pass-at-k.html").is_file())

    def test_aggregate_means_pass_at_k_over_attempted_tasks(self):
        tasks = [{"id": "a", "title": "A", "difficulty": "easy"}, {"id": "b", "title": "B", "difficulty": "easy"}]
        summaries = {
            "a": {"models": [{"model": "m", "n": 2, "pass": 2, "fail": 0, "needs_review": 0, "error": 0, "not_applied": 0,
                              "resolved": 2, "pass_at_k": {"1": 1.0}}]},
            "b": {"models": [{"model": "m", "n": 2, "pass": 0, "fail": 2, "needs_review": 0, "error": 0, "not_applied": 1,
                              "resolved": 0, "pass_at_k": {"1": 0.0}},
                             {"model": "control-reference", "n": 1, "pass": 1, "fail": 0, "needs_review": 0, "error": 0,
                              "not_applied": 0, "resolved": 1, "pass_at_k": {"1": 1.0}}]},
        }
        results = dataset.aggregate(tasks, summaries, [1])
        model = results["models"][0]
        self.assertEqual(model["model"], "m")
        self.assertEqual((model["tasks"], model["solved"], model["samples"], model["not_applied"]), (2, 1, 4, 1))
        self.assertEqual(model["mean_pass_at_k"]["1"], 0.5)
        self.assertEqual(results["models"][1]["coverage"], 0.5)
        html = dataset.leaderboard_html(results)
        self.assertIn('href="tasks/a/pass-at-k.html"', html)
        self.assertIn("not run", html)
        self.assertIn("| m | 2 | 1 | 4 |", dataset.leaderboard_markdown(results))
        json.dumps(results)


if __name__ == "__main__":
    unittest.main()
