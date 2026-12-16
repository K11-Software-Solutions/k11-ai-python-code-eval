"""Mutation testing of a task's tests."""

from pathlib import Path
import json
import subprocess
import sys
import unittest

from k11_eval import collect, mutate
from k11_eval.score import markdown, scorecard_html

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_score  # noqa: E402 - the module, so its TestCase is not collected twice

BEFORE = b'''def in_range(x, low, high):
    """True when low <= x <= high."""
    # a comment that must survive
    return low <= x < high
'''
AFTER = BEFORE.replace(b"x < high", b"x <= high")


class MutantTests(unittest.TestCase):
    def test_only_changed_lines_are_mutated_and_formatting_is_kept(self):
        mutants = mutate.mutants_for_files([("ranges.py", BEFORE, AFTER)])
        self.assertEqual([m.description for m in mutants],
                         ["line 4: <= -> <", "line 4: <= -> <", "line 4: return None"])
        for mutant in mutants:
            self.assertIn(b"# a comment that must survive", mutant.source)
            compile(mutant.source, "ranges.py", "exec")
            self.assertNotEqual(mutant.source, AFTER)
        self.assertEqual(len({m.source for m in mutants}), len(mutants))

    def test_operators(self):
        source = (b"def f(a, b, flag, items):\n"
                  b"    total = 0\n"
                  b"    total += a * 2\n"
                  b"    if flag and not items:\n"
                  b"        return True\n"
                  b"    return a - b > 1 or a in items\n")
        operators = {m.operator for m in mutate.mutants_for_source("f.py", source, set(range(1, 7)))}
        self.assertEqual(operators, {"constant", "arithmetic", "condition", "boolean", "negation", "return", "compare"})

    def test_new_files_unparsable_files_and_limits(self):
        self.assertTrue(mutate.mutants_for_files([("new.py", None, b"def f(x):\n    return x + 1\n")]))
        self.assertEqual(mutate.mutants_for_files([("bad.py", None, b"def (:\n")]), [])
        self.assertEqual(mutate.mutants_for_files([("notes.txt", None, b"x < 1\n")]), [])
        many = b"".join(f"V{n} = {n} + 1\n".encode() for n in range(40))
        picked = mutate.mutants_for_files([("many.py", None, many)], limit=5)
        self.assertEqual(len(picked), 5)
        self.assertLess(picked[0].line, picked[-1].line)

    def test_summary(self):
        results = [{"mutant": {"id": "m1"}, "outcome": "killed"}, {"mutant": {"id": "m2"}, "outcome": "survived"},
                   {"mutant": {"id": "m3"}, "outcome": "error"}]
        summary = mutate.summarize(results)
        self.assertEqual((summary["killed"], summary["survived"], summary["errors"], summary["score"]), (1, 1, 1, 0.5))
        self.assertIsNone(mutate.summarize([])["score"])


class ScorerTests(unittest.TestCase):
    git = test_score.ScoreTests.git
    commit = test_score.ScoreTests.commit
    write_run = test_score.ScoreTests.write_run
    report = test_score.ScoreTests.report

    def setUp(self):
        test_score.ScoreTests.setUp(self)

    def git_env(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), *args], text=True).strip()

    def collector_mutants(self):
        return collect.mutant_commits(self.repo, self.base, self.reference, 20)

    def write_mutant(self, number, sha, record, code, target, kept="", **overrides):
        self.write_run(f"reference.mutant-{number}", sha, code, target, kept, mutant=record, **overrides)

    def test_collector_builds_one_commit_per_mutant_on_the_reference(self):
        commits = self.collector_mutants()
        self.assertTrue(commits)
        for record, sha in commits:
            self.assertEqual(self.git_env("rev-parse", f"{sha}^"), self.reference)
            self.assertEqual(self.git_env("diff", "--name-only", self.reference, sha), "model.py")
        self.assertEqual(commits, self.collector_mutants())  # deterministic
        self.assertEqual(commits[0][0]["id"], "m1")

    def test_killed_mutants_pass_task_validation(self):
        for number, (record, sha) in enumerate(self.collector_mutants(), 1):
            self.write_mutant(number, sha, record, 1, "<failure/>")
        report = self.report()
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["mutation"]["score"], 1.0)
        check = next(item for item in report["task_validation"] if "mutation" in item["check"])
        self.assertEqual(check["status"], "pass")
        self.assertIn("Mutation testing", markdown(report))
        self.assertIn("Mutation testing", scorecard_html(report))

    def test_surviving_mutants_are_reported_and_enforced(self):
        commits = self.collector_mutants()
        for number, (record, sha) in enumerate(commits, 1):
            self.write_mutant(number, sha, record, 0, "")
        report = self.report()
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["mutation"]["score"], 0.0)
        self.assertEqual(len(report["mutation"]["surviving"]), len(commits))
        check = next(item for item in report["task_validation"] if "mutation" in item["check"])
        self.assertEqual(check["status"], "warn")
        self.assertIn("mutant(s) of the reference fix also pass", report["verdict_summary"]["text"])
        policy = json.loads(self.policy.read_text())
        policy["mutation"] = {"mode": "enforce", "min_score": 0.5}
        self.policy.write_text(json.dumps(policy))
        report = self.report()
        self.assertEqual(report["verdict"], "NEEDS_REVIEW")
        self.assertEqual(report["verdict_summary"]["category"], "task_issue")
        check = next(item for item in report["task_validation"] if "mutation" in item["check"])
        self.assertEqual(check["status"], "fail")

    def test_mutant_runs_that_are_not_mutants_are_errors(self):
        (record, sha), *_ = self.collector_mutants()
        self.write_mutant(1, self.head, record, 0, "")              # not a child of the reference
        self.git("switch", "-q", "--detach", self.reference)
        (self.repo / "extra.py").write_text("X = 1\n")
        two_files = self.commit("two files", "VALUE = 9\n")
        self.write_mutant(2, two_files, record, 0, "")              # changes more than one file
        self.write_mutant(3, sha, record, 0, "", image="sha256:" + "e" * 64)
        self.write_mutant(4, sha, record, 137, "", oom_killed=True)
        report = self.report()
        mutation = report["mutation"]
        self.assertEqual((mutation["errors"], mutation["score"]), (4, None))
        self.assertEqual(report["verdict"], "PASS")
        self.assertIn("not a child of the reference", json.dumps(mutation["problems"]))

    def test_timeouts_and_broken_runs_count_as_killed(self):
        (record, sha), *_ = self.collector_mutants()
        self.write_mutant(1, sha, record, 124, "")
        self.write_mutant(2, sha, record, 2, "")
        self.assertEqual(self.report()["mutation"]["killed"], 2)

    def test_invalid_mutation_policy(self):
        from k11_eval.score import EvidenceError
        for bad in ({"min_score": 2}, {"mode": "loud"}, {"typo": 1}, []):
            with self.subTest(bad=bad):
                policy = json.loads(self.policy.read_text())
                policy["mutation"] = bad
                self.policy.write_text(json.dumps(policy))
                with self.assertRaises((EvidenceError, ValueError)):
                    self.report()


if __name__ == "__main__":
    unittest.main()
