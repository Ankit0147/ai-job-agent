import tempfile
import unittest
from pathlib import Path

from ai_job_agent.memory import AgentMemory
from ai_job_agent.models import CandidateProfile, JobDescription
from ai_job_agent.scoring import score_job

PROFILE = CandidateProfile.from_dict(
    {"name": "Sample", "skills": ["Python"], "preferred_locations": ["Hyderabad"]}
)
JOB = JobDescription.from_dict(
    {
        "title": "Python Developer",
        "company": "SampleCo",
        "location": "Hyderabad",
        "required_skills": ["Python", "Docker"],
    }
)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "memory.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def test_preferences_round_trip_and_persist_across_sessions(self):
        with AgentMemory(self.db) as memory:
            memory.remember_preference("preferred_locations", ["Hyderabad"])
            memory.remember_preference("remote_ok", True)
            memory.remember_preference("note", "plain string")
        with AgentMemory(self.db) as reopened:
            self.assertEqual(
                reopened.get_preference("preferred_locations"), ["Hyderabad"]
            )
            self.assertIs(reopened.get_preference("remote_ok"), True)
            self.assertEqual(reopened.get_preference("note"), "plain string")
            self.assertIsNone(reopened.get_preference("missing"))

    def test_preference_update_overwrites(self):
        with AgentMemory(self.db) as memory:
            memory.remember_preference("min_salary_lpa", 4)
            memory.remember_preference("min_salary_lpa", 5)
            self.assertEqual(memory.get_preference("min_salary_lpa"), 5)

    def test_scored_job_is_remembered_and_rescoring_updates_not_duplicates(self):
        result = score_job(PROFILE, JOB)
        with AgentMemory(self.db) as memory:
            first_id = memory.record_scored_job(JOB, result)
            second_id = memory.record_scored_job(JOB, result)
            self.assertEqual(first_id, second_id)
            jobs = memory.list_scored_jobs()
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["matched_skills"], ["python"])
            self.assertEqual(jobs[0]["missing_skills"], ["docker"])

    def test_list_scored_jobs_filters_by_min_score(self):
        with AgentMemory(self.db) as memory:
            memory.record_scored_job(JOB, score_job(PROFILE, JOB))
            self.assertEqual(len(memory.list_scored_jobs(min_score=0)), 1)
            self.assertEqual(len(memory.list_scored_jobs(min_score=99)), 0)

    def test_approved_draft_status_and_history(self):
        with AgentMemory(self.db) as memory:
            saved = memory.save_approved_draft(JOB, "draft text")
            self.assertEqual(saved["status"], "ready_to_apply")
            updated = memory.update_application_status(
                saved["id"], "applied", note="Submitted by human"
            )
            self.assertEqual(updated["status"], "applied")
            self.assertEqual(
                [event["status"] for event in updated["history"]],
                ["ready_to_apply", "applied"],
            )
            self.assertEqual(len(memory.list_applications(status="applied")), 1)
            self.assertEqual(len(memory.list_applications(status="offer")), 0)

    def test_invalid_status_rejected(self):
        with AgentMemory(self.db) as memory:
            saved = memory.save_approved_draft(JOB, "draft")
            with self.assertRaises(ValueError):
                memory.update_application_status(saved["id"], "auto_applied")
            with self.assertRaises(KeyError):
                memory.update_application_status(9999, "applied")

    def test_recall_searches_across_memory_kinds(self):
        with AgentMemory(self.db) as memory:
            memory.remember_preference("target_role", "Python Developer")
            memory.record_scored_job(JOB, score_job(PROFILE, JOB))
            memory.save_approved_draft(JOB, "draft")
            found = memory.recall("python")
            self.assertIn("target_role", found["preferences"])
            self.assertEqual(len(found["scored_jobs"]), 1)
            self.assertEqual(len(found["applications"]), 1)
            self.assertEqual(memory.recall("no-such-thing")["scored_jobs"], [])


if __name__ == "__main__":
    unittest.main()
