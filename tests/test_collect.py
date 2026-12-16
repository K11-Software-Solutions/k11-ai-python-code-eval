from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest

from unittest import mock
import json

import collect
from collect import CollectError, docker_command, export_snapshot, normalize_static, parse_env


class CollectTests(unittest.TestCase):
    def test_snapshot_comes_from_git_objects_not_the_worktree(self):
        with TemporaryDirectory() as temp:
            repo = Path(temp) / "repo"
            repo.mkdir()
            git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
            subprocess.run([*git, "init", "-q"], check=True)
            (repo / "units.py").write_text("VALUE = 1\n", encoding="utf-8")
            subprocess.run([*git, "add", "."], check=True)
            subprocess.run([*git, "commit", "-qm", "c"], check=True)
            sha = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
            (repo / "units.py").write_text("VALUE = 'dirty'\n", encoding="utf-8")
            out = export_snapshot(repo, sha, Path(temp) / "case")
            self.assertEqual((out / "units.py").read_text(encoding="utf-8"), "VALUE = 1\n")
            with self.assertRaisesRegex(CollectError, "full lowercase"):
                export_snapshot(repo, "HEAD", Path(temp) / "other")

    def test_docker_command_is_locked_down_and_never_shell_interpolates_args(self):
        command = docker_command("n", "sha256:" + "a" * 64, "/tmp/case", "/tmp/suite", ["-k", "a; rm -rf /"],
                                 {"PYTHONPATH": "/x"})
        joined = " ".join(command)
        for flag in ("--network none", "--read-only", "--cap-drop ALL", "no-new-privileges", "--pids-limit 128"):
            self.assertIn(flag, joined)
        self.assertIn("target=/suite,readonly", joined)
        self.assertIn("PYTHONPATH=/x", command)
        self.assertNotIn("PYTHONPATH=/case", command)
        self.assertEqual(command[-3:], ["k11", "-k", "a; rm -rf /"])

    def test_mount_paths_and_env_are_validated(self):
        with self.assertRaisesRegex(CollectError, "commas"):
            docker_command("n", "img", "/tmp/a,b")
        self.assertEqual(parse_env(["A=1", "B=x=y"]), {"A": "1", "B": "x=y"})
        with self.assertRaises(CollectError):
            parse_env(["bad name=1"])

    def test_plugin_mount_and_static_output_parsing(self):
        command = docker_command("n", "img", "/tmp/case", plugin=True, env={"PYTHONPATH": "/x"})
        self.assertIn("PYTHONPATH=/x:/k11", command)
        self.assertEqual(command[-3:], ["-p", "k11_order", "/suite"])
        ruff = b'[{"filename": "/case/pkg/m.py", "location": {"row": 4, "column": 1}, "code": "F401", "message": "unused"}]'
        self.assertEqual(normalize_static("ruff", ruff), [{"path": "pkg/m.py", "line": 4, "code": "F401", "message": "unused"}])
        mypy = b'pkg/m.py:3: error: Incompatible return value type (got "int", expected "str")  [return-value]\nnote line\n'
        self.assertEqual(normalize_static("mypy", mypy), [{"path": "pkg/m.py", "line": 3, "code": "return-value",
                                                           "message": 'Incompatible return value type (got "int", expected "str")'}])

    def test_plugin_ids_match_pytest_junit_ids(self):
        try:
            import pytest  # noqa: F401
        except ImportError:
            self.skipTest("pytest is not installed")
        import os, sys
        from score import parse_junit
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "pkg").mkdir()
            (root / "pkg" / "test_x.py").write_text(
                "import pytest\nclass TestA:\n    def test_m(self):\n        pass\n"
                "@pytest.mark.parametrize('v', [1, 'a b'])\ndef test_p(v):\n    pass\ndef test_plain():\n    pass\n",
                encoding="utf-8")
            plugin = str(Path(__file__).resolve().parents[1] / "pytest_plugin")
            env = {**os.environ, "PYTHONPATH": plugin, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
            subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--junitxml", str(root / "all.xml"), "pkg"],
                           cwd=root, env=env, capture_output=True, check=True)
            ids = sorted(parse_junit(root / "all.xml"))
            self.assertEqual(len(ids), 4)
            for test in ids:
                run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "k11_order",
                                      "--junitxml", str(root / "one.xml"), "pkg"], cwd=root,
                                     env={**env, "K11_SELECT": test}, capture_output=True)
                self.assertEqual(run.returncode, 0, run.stdout)
                self.assertEqual(list(parse_junit(root / "one.xml")), [test])


    def test_performance_runs_time_only_the_policy_tests(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            policy = root / "policy.json"
            policy.write_text(json.dumps({"performance": {"tests": ["suite::test_big"]}}), encoding="utf-8")
            self.assertEqual(collect.performance_tests(policy), ["suite::test_big"])
            policy.write_text(json.dumps({"fail_to_pass": []}), encoding="utf-8")
            with self.assertRaises(CollectError):
                collect.performance_tests(policy)
            details = {"Image": "sha256:" + "1" * 64, "HostConfig": {"NetworkMode": "none"}, "State": {"OOMKilled": False}}
            commands = []

            def fake_run(command, name, timeout, label):
                commands.append(command)
                return 0, b"<testsuite/>", b"", details

            with mock.patch.object(collect, "export_snapshot", side_effect=lambda repo, sha, dest: dest), \
                    mock.patch.object(collect, "run_container", side_effect=fake_run):
                for phase in ("base", "candidate"):
                    collect.capture(root, "img", root / "ev", phase, "a" * 40, perf_tests=["suite::test_big"], perf_runs=2)
            names = sorted(path.name for path in (root / "ev").glob("*.json"))
            self.assertEqual(names, ["base.json", "candidate.json", "candidate.perf-1.json", "candidate.perf-2.json"])
            record = json.loads((root / "ev" / "candidate.perf-2.json").read_text())
            self.assertEqual((record["perf"], record["run"]), (["suite::test_big"], 2))
            self.assertIn("K11_SELECT=suite::test_big", commands[-1])
            self.assertIn("/k11", " ".join(commands[-1]))

if __name__ == "__main__":
    unittest.main()
