from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest

from collect import CollectError, docker_command, export_snapshot, parse_env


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


if __name__ == "__main__":
    unittest.main()
