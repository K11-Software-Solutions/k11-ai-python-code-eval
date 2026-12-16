from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import unittest
import urllib.error

from k11_eval.publish import annotation_commands, sarif, comment_body, outputs, pull_request_number, upsert_comment, write_outputs


REPORT = {
    "verdict": "FAIL", "weight_passing": 60, "failed_tests": ["suite::test_kept"],
    "annotations": [
        {"level": "error", "path": "pkg/a,b.py", "line": 3, "title": "K11: check", "message": "bad\n50% done"},
        {"level": "warning", "path": "x.py", "title": "t", "message": "file level"},
    ],
    "areas": [{"id": key, "status": status} for key, status in
              (("python", "PASS"), ("testing", "FAIL"), ("docker", "PASS"), ("benchmark", "FAIL"), ("git", "PASS"))],
}


class PublishTests(unittest.TestCase):
    def test_annotations_escape_workflow_command_syntax(self):
        commands = list(annotation_commands(REPORT))
        self.assertEqual(commands[0], "::error file=pkg/a%2Cb.py,line=3,title=K11%3A check::bad%0A50%25 done")
        self.assertEqual(commands[1], "::warning file=x.py,title=t::file level")

    def test_outputs_cover_areas_and_failed_tests(self):
        values = outputs(REPORT, Path("/reports"))
        self.assertEqual(values["failed-areas"], "testing,benchmark")
        self.assertEqual(json.loads(values["failed-tests"]), ["suite::test_kept"])
        self.assertEqual(values["benchmark-status"], "FAIL")
        self.assertEqual(values["findings-count"], "2")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "out"
            write_outputs({"failed-tests": 'a\nb'}, path)
            text = path.read_text(encoding="utf-8")
            delimiter = text.split("<<", 1)[1].split("\n", 1)[0]
            self.assertEqual(text, f"failed-tests<<{delimiter}\na\nb\n{delimiter}\n")

    def test_pull_request_number_from_event_or_input(self):
        with TemporaryDirectory() as temp:
            event = Path(temp) / "event.json"
            event.write_text(json.dumps({"pull_request": {"number": 7}}), encoding="utf-8")
            self.assertEqual(pull_request_number("", str(event)), 7)
            self.assertEqual(pull_request_number("12", str(event)), 12)
            event.write_text(json.dumps({"ref": "refs/heads/main"}), encoding="utf-8")
            self.assertIsNone(pull_request_number("", str(event)))

    def test_sticky_comment_updates_then_falls_back_to_create(self):
        marker, body = comment_body("# Scorecard", "unit")
        calls = []

        def fake(api, token, method, path, payload=None):
            calls.append((method, path))
            if method == "GET":
                return [{"id": 1, "body": "other"}, {"id": 9, "body": f"{marker}\nold"}]
            if method == "PATCH" and len(calls) == 2 and fail[0]:
                raise urllib.error.HTTPError(path, 403, "forbidden", {}, io.BytesIO())
            return {"html_url": f"https://example.invalid/{method}"}

        fail = [False]
        self.assertTrue(upsert_comment("api", "t", "o/r", 5, body, marker, send=fake).endswith("PATCH"))
        self.assertEqual(calls[-1], ("PATCH", "/repos/o/r/issues/comments/9"))
        calls.clear()
        fail[0] = True
        self.assertTrue(upsert_comment("api", "t", "o/r", 5, body, marker, send=fake).endswith("POST"))
        self.assertEqual(calls[-1], ("POST", "/repos/o/r/issues/5/comments"))

    def test_sarif_maps_findings_to_rules_and_locations(self):
        log = sarif({**REPORT, "commits": {"candidate": "c" * 40},
                     "annotations": [{**REPORT["annotations"][0], "rule": "anti-gaming"}, REPORT["annotations"][1]]})
        run = log["runs"][0]
        self.assertEqual(log["version"], "2.1.0")
        first, second = run["results"]
        self.assertEqual((first["ruleId"], first["level"]), ("k11/anti-gaming", "error"))
        self.assertEqual(first["locations"][0]["physicalLocation"]["region"], {"startLine": 3})
        self.assertEqual(run["tool"]["driver"]["rules"][first["ruleIndex"]]["id"], "k11/anti-gaming")
        self.assertEqual(second["ruleId"], "k11/python-quality")
        self.assertEqual(second["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], "x.py")

    def test_comment_is_truncated(self):
        _, body = comment_body("x" * 70_000, "k")
        self.assertLess(len(body), 61_000)
        self.assertIn("truncated", body)


if __name__ == "__main__":
    unittest.main()
