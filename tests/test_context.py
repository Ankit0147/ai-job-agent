import unittest

from ai_job_agent.context import build_context, estimate_tokens
from ai_job_agent.llm import DisabledLLM, explain_with_llm
from ai_job_agent.models import CandidateProfile, JobDescription
from ai_job_agent.scoring import score_job

PROFILE = CandidateProfile.from_dict(
    {
        "name": "Sample Candidate",
        "headline": "Full-stack + AI",
        "skills": ["Python", "React", "RAG"],
        "preferred_locations": ["Hyderabad"],
        "summary": "Long summary. " * 60,
        "projects": ["Project one " * 30, "Project two " * 30],
    }
)
JOB = JobDescription.from_dict(
    {
        "title": "AI Engineer",
        "company": "SampleCo",
        "location": "Hyderabad",
        "required_skills": ["Python", "RAG"],
        "description": "Detailed job description. " * 120,
    }
)
RESULT = score_job(PROFILE, JOB)
MEMORIES = {
    "preferences": {"remote_ok": True},
    "scored_jobs": [
        {"title": "Old Role", "company": "OldCo", "score": 70.0}
    ],
    "applications": [
        {"title": "Old Role", "company": "OldCo", "status": "ready_to_apply"}
    ],
}


class ContextTests(unittest.TestCase):
    def test_estimate_tokens(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertEqual(estimate_tokens("abcd"), 1)
        self.assertEqual(estimate_tokens("a" * 41), 11)

    def test_budget_is_always_respected(self):
        for budget in (25, 60, 120, 300, 800, 5000):
            bundle = build_context(PROFILE, JOB, RESULT, MEMORIES, budget)
            self.assertLessEqual(bundle.estimated_tokens, budget, budget)
            self.assertEqual(bundle.token_budget, budget)

    def test_high_priority_sections_survive_tight_budget(self):
        bundle = build_context(PROFILE, JOB, RESULT, MEMORIES, token_budget=120)
        self.assertIn("instructions", bundle.included_sections)
        self.assertIn("candidate", bundle.included_sections)
        self.assertIn("job_description", bundle.truncated_sections)
        self.assertIn("candidate_detail", bundle.truncated_sections)

    def test_generous_budget_includes_everything(self):
        bundle = build_context(PROFILE, JOB, RESULT, MEMORIES, token_budget=10000)
        self.assertEqual(bundle.truncated_sections, [])
        for section in (
            "instructions", "candidate", "job", "score",
            "memory", "job_description", "candidate_detail",
        ):
            self.assertIn(section, bundle.included_sections)

    def test_invalid_budget_rejected(self):
        with self.assertRaises(ValueError):
            build_context(PROFILE, JOB, RESULT, MEMORIES, token_budget=0)


class LlmInterfaceTests(unittest.TestCase):
    def test_disabled_llm_falls_back_to_deterministic_explanation(self):
        text = explain_with_llm(PROFILE, JOB, RESULT, llm=DisabledLLM())
        self.assertIn("Matched", text)

    def test_custom_llm_receives_budgeted_context(self):
        seen = {}

        class FakeLLM:
            def generate(self, prompt):
                seen["prompt"] = prompt
                return "Fake explanation."

        text = explain_with_llm(
            PROFILE, JOB, RESULT, MEMORIES, llm=FakeLLM(), token_budget=200
        )
        self.assertEqual(text, "Fake explanation.")
        self.assertIn("[candidate]", seen["prompt"])
        self.assertLessEqual(estimate_tokens(seen["prompt"]), 260)


if __name__ == "__main__":
    unittest.main()
