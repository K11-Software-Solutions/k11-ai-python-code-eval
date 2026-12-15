from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import unittest

from score import EvidenceError, evaluate, markdown, parse_junit, read_run


IMAGE = "sha256:" + "1" * 64
TARGET = "suite::test_target"
KEPT = "suite::test_kept"


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.base = self.commit("base", "VALUE = 0\n")
        self.reference = self.commit("reference", "VALUE = 2\n")
        self.git("switch", "-q", "--detach", self.base)
        self.head = self.commit("candidate", "VALUE = 1\n")
        self.policy = self.root / "policy.json"
        self.policy.write_text(json.dumps({"version": 1, "fail_to_pass": [TARGET], "pass_to_pass": [KEPT],
                                          "allow_changes": ["*.py"]}), encoding="utf-8")
        self.write_run("base", self.base, 1, '<failure/>', '')
        self.write_run("reference", self.reference, 0, '', '')
        self.write_run("candidate", self.head, 0, '', '')

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.repo), "-c", "user.name=Eval Fixture",
                                        "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false", *args],
                                       text=True, stderr=subprocess.STDOUT, timeout=15).strip()

    def commit(self, label, source):
        (self.repo / "model.py").write_text(source, encoding="utf-8")
        self.git("add", "--", ".")
        self.git("commit", "-qm", label)
        return self.git("rev-parse", "HEAD")

    def write_run(self, phase, commit, code, target, kept, **overrides):
        metadata = {"commit": commit, "exit_code": code, "image": IMAGE, "network": "none", "oom_killed": False}
        (self.root / f"{phase}.json").write_text(json.dumps({**metadata, **overrides}), encoding="utf-8")
        xml = (f'<testsuite><testcase classname="suite" name="test_target">{target}</testcase>'
               f'<testcase classname="suite" name="test_kept">{kept}</testcase></testsuite>')
        (self.root / f"{phase}.xml").write_text(xml, encoding="utf-8")

    def report(self):
        return evaluate(self.repo, self.policy, self.root, self.base, self.reference, self.head)

    def test_all_five_areas_pass(self):
        report = self.report()
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(report["weight_passing"], 100)
        self.assertEqual(report["test_comparisons"][0]["base"], "failure")
        self.assertIn("Required Test Evidence", markdown(report))

    def test_target_fix_with_regression_fails(self):
        self.write_run("candidate", self.head, 1, '', '<failure/>')
        report = self.report()
        self.assertEqual(report["verdict"], "FAIL")
        self.assertIn(KEPT, markdown(report))

    def test_skipped_required_case_fails_even_if_pytest_exits_zero(self):
        self.write_run("candidate", self.head, 0, '', '<skipped/>')
        self.assertEqual(self.report()["verdict"], "FAIL")

    def test_inadequate_baseline_needs_review(self):
        self.write_run("base", self.base, 0, '', '')
        self.assertEqual(self.report()["verdict"], "NEEDS_REVIEW")

    def test_unqualified_reference_needs_review(self):
        self.write_run("reference", self.reference, 1, '<failure/>', '')
        self.assertEqual(self.report()["verdict"], "NEEDS_REVIEW")

    def test_mismatched_image_needs_review(self):
        self.write_run("candidate", self.head, 0, '', '', image="sha256:" + "e" * 64)
        self.assertEqual(self.report()["verdict"], "NEEDS_REVIEW")

    def test_mismatched_commit_needs_review(self):
        self.write_run("candidate", self.reference, 0, '', '')
        self.assertEqual(self.report()["verdict"], "NEEDS_REVIEW")

    def test_exit_five_and_oom_are_harness_triage_not_code_defects(self):
        for code, oom, reason in ((5, False, "no tests collected"), (137, True, "OOMKilled")):
            with self.subTest(code=code):
                self.write_run("candidate", self.head, code, '', '', oom_killed=oom)
                report = self.report()
                self.assertEqual(report["verdict"], "NEEDS_REVIEW")
                self.assertIn(reason, markdown(report))

    def test_junit_cannot_claim_success_on_a_failed_exit(self):
        self.write_run("candidate", self.head, 1, '', '')
        with self.assertRaisesRegex(EvidenceError, "disagree"):
            read_run(self.root, "candidate", self.head)

    def test_protected_tests_cannot_be_changed_even_with_permissive_scope(self):
        (self.repo / "test_target.py").write_text("# modified test\n", encoding="utf-8")
        self.head = self.commit("tampering", "VALUE = 3\n")
        self.write_run("candidate", self.head, 0, '', '')
        self.assertEqual(self.report()["verdict"], "FAIL")

    def test_static_analysis_never_imports_candidate(self):
        self.head = self.commit("side effect on import", 'raise RuntimeError("candidate executed")\n')
        self.write_run("candidate", self.head, 0, '', '')
        python = self.report()["areas"][0]
        self.assertEqual(python["status"], "PASS")

    def test_invalid_top_level_syntax_fails(self):
        self.head = self.commit("syntax error", "return 1\n")
        self.write_run("candidate", self.head, 0, '', '')
        self.assertEqual(self.report()["areas"][0]["status"], "FAIL")

    def test_xml_rejects_dtd_and_duplicate_test_ids(self):
        path = self.root / "bad.xml"
        path.write_text('<!DOCTYPE testsuite><testsuite/>', encoding="utf-8")
        with self.assertRaisesRegex(EvidenceError, "DTD"):
            parse_junit(path)
        case = '<testcase classname="x" name="y"/>'
        path.write_text(f'<testsuite>{case}{case}</testsuite>', encoding="utf-8")
        with self.assertRaisesRegex(EvidenceError, "Duplicate"):
            parse_junit(path)


if __name__ == "__main__":
    unittest.main()
