from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import importlib.util
import json
import subprocess
import unittest


ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("k11_generate", ROOT / "dataset" / "generate.py")
generate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(generate)


class FakeMessages:
    def __init__(self, response):
        self.response, self.calls = response, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def reply(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, stop_details=None, content=[SimpleNamespace(type="text", text=text)])


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.task = generate.load_dataset().load_tasks(ROOT / "dataset" / "tasks", {"mean-floor-division"})[0]

    def test_prompt_never_includes_tests(self):
        _, text = generate.prompt(self.task)
        self.assertIn("<issue>", text)
        self.assertNotIn("def test_", text)

    def test_answer_becomes_a_patch_that_applies(self):
        before, text = generate.prompt(self.task)
        fixed = before.replace("//", "/")
        messages = FakeMessages(reply(json.dumps({"module_source": fixed})))
        source, reason = generate.ask(SimpleNamespace(messages=messages), "claude-opus-5-5", "medium", text)
        self.assertIsNone(reason)
        call = messages.calls[0]
        self.assertEqual(call["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("fallbacks", call)
        with TemporaryDirectory() as temp:
            module = Path(temp) / self.task["module"]
            module.write_text(before, encoding="utf-8")
            patch = Path(temp) / "fix.patch"
            patch.write_text(generate.to_patch(self.task["module"], before, source), encoding="utf-8")
            subprocess.run(["git", "apply", str(patch)], cwd=temp, check=True)
            self.assertEqual(module.read_text(encoding="utf-8"), fixed)

    def test_refusal_and_bad_json_are_skipped(self):
        for response, expected in ((reply("", "refusal"), "refused"), (reply("not json"), "JSON"),
                                   (reply("{}", "max_tokens"), "cut off")):
            source, reason = generate.ask(SimpleNamespace(messages=FakeMessages(response)), "m", "low", "x")
            self.assertIsNone(source)
            self.assertIn(expected, reason)


if __name__ == "__main__":
    unittest.main()
