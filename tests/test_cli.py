import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from ai_job_agent.cli import main
from ai_job_agent.memory import AgentMemory


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "cli.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            exit_code = main(["--db", self.db, *argv])
        return exit_code, buffer.getvalue()

    def test_demo_without_approval_saves_no_draft(self):
        # stdin is not a TTY under the test runner, so no prompt happens
        # and the approval gate stays closed.
        exit_code, output = self.run_cli("demo")
        self.assertEqual(exit_code, 0)
        self.assertIn("SAMPLE", output)
        self.assertIn("draft was NOT saved", output)
        with AgentMemory(self.db) as memory:
            self.assertEqual(memory.list_applications(), [])
            self.assertEqual(len(memory.list_scored_jobs()), 3)

    def test_demo_with_approve_flag_saves_ready_to_apply_draft(self):
        exit_code, output = self.run_cli("demo", "--approve")
        self.assertEqual(exit_code, 0)
        self.assertIn("ready_to_apply", output)
        self.assertIn("Nothing was submitted", output)
        with AgentMemory(self.db) as memory:
            applications = memory.list_applications()
            self.assertEqual(len(applications), 1)
            self.assertEqual(applications[0]["status"], "ready_to_apply")

    def test_packaged_sample_data_matches_repo_data(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("sample_profile.json", "sample_jobs.json"):
            self.assertEqual(
                (root / "data" / name).read_text(encoding="utf-8"),
                (root / "src" / "ai_job_agent" / "sample_data" / name).read_text(
                    encoding="utf-8"
                ),
                name,
            )

    def test_remember_and_recall_commands(self):
        self.run_cli("remember", "--key", "remote_ok", "--value", "true")
        _, output = self.run_cli("recall", "--query", "remote")
        self.assertIn("remote_ok", output)


if __name__ == "__main__":
    unittest.main()
