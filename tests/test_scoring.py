import unittest

from ai_job_agent.models import CandidateProfile, JobDescription
from ai_job_agent.scoring import extract_skills, normalize_skill, rank_jobs, score_job


def profile(**overrides):
    data = {
        "name": "Sample Candidate",
        "skills": ["Python", "React.js", "Node.js", "REST APIs", "SQL", "RAG"],
        "experience_years": 0,
        "graduation_year": 2027,
        "preferred_locations": ["Hyderabad"],
        "remote_ok": True,
        "willing_to_relocate": False,
    }
    data.update(overrides)
    return CandidateProfile.from_dict(data)


def job(**overrides):
    data = {
        "title": "Software Engineer",
        "company": "SampleCo",
        "location": "Hyderabad",
        "required_skills": ["Python", "React", "Node.js", "SQL"],
        "preferred_skills": ["RAG", "Docker"],
        "min_experience_years": 0,
        "eligible_graduation_years": [2027],
    }
    data.update(overrides)
    return JobDescription.from_dict(data)


class NormalizeAndExtractTests(unittest.TestCase):
    def test_aliases_normalize_to_canonical(self):
        self.assertEqual(normalize_skill("React.js"), "react")
        self.assertEqual(normalize_skill("JS"), "javascript")
        self.assertEqual(normalize_skill(" Postgres "), "postgresql")
        self.assertEqual(normalize_skill("Unknown Skill"), "unknown skill")

    def test_extract_skills_from_free_text(self):
        found = extract_skills("We use Python, React and REST APIs with MongoDB.")
        self.assertEqual(found, ["python", "react", "rest apis", "mongodb"])

    def test_extract_does_not_match_java_inside_javascript(self):
        self.assertNotIn("java", extract_skills("Strong JavaScript required"))
        self.assertIn("java", extract_skills("Strong Java required"))


class ScoreJobTests(unittest.TestCase):
    def test_strong_match_scores_high_and_is_eligible(self):
        result = score_job(profile(), job())
        self.assertEqual(result.matched_skills, ["python", "react", "node.js", "sql"])
        self.assertEqual(result.missing_skills, [])
        self.assertEqual(result.matched_preferred_skills, ["rag"])
        self.assertTrue(result.eligible)
        # 55 required + 7.5 preferred (1/2) + 15 experience + 15 location
        self.assertEqual(result.score, 92.5)

    def test_missing_skills_lower_score_and_are_reported(self):
        result = score_job(
            profile(), job(required_skills=["Python", "Java", "Kafka", "AWS"])
        )
        self.assertEqual(result.missing_skills, ["java", "kafka", "aws"])
        self.assertLess(result.score, 60)

    def test_no_preferred_skills_redistributes_weight(self):
        result = score_job(profile(), job(preferred_skills=[]))
        self.assertEqual(result.score, 100.0)

    def test_required_skills_extracted_from_description_when_not_listed(self):
        result = score_job(
            profile(),
            job(
                required_skills=[],
                preferred_skills=[],
                description="Python and SQL role using Docker.",
            ),
        )
        self.assertEqual(result.matched_skills, ["python", "sql"])
        self.assertEqual(result.missing_skills, ["docker"])

    def test_location_mismatch_without_relocation_is_ineligible(self):
        result = score_job(profile(), job(location="Pune"))
        self.assertFalse(result.eligibility["location_ok"])
        self.assertTrue(result.eligibility["relocation_needed"])
        self.assertFalse(result.eligible)
        self.assertEqual(result.breakdown["location"], 0.0)

    def test_relocation_willingness_restores_location_eligibility(self):
        result = score_job(
            profile(willing_to_relocate=True), job(location="Pune")
        )
        self.assertTrue(result.eligibility["location_ok"])
        self.assertTrue(result.eligible)
        self.assertEqual(result.breakdown["location"], 10.0)

    def test_remote_role_matches_remote_candidate(self):
        result = score_job(profile(), job(location="Anywhere", remote=True))
        self.assertTrue(result.eligibility["location_ok"])
        self.assertEqual(result.breakdown["location"], 15.0)

    def test_graduation_year_outside_eligible_set(self):
        result = score_job(profile(), job(eligible_graduation_years=[2023, 2024]))
        self.assertFalse(result.eligibility["graduation_ok"])
        self.assertFalse(result.eligible)

    def test_unknown_graduation_eligibility_does_not_block(self):
        result = score_job(profile(), job(eligible_graduation_years=[]))
        self.assertIsNone(result.eligibility["graduation_ok"])
        self.assertTrue(result.eligible)

    def test_experience_shortfall_is_partial_credit_and_flagged(self):
        result = score_job(profile(experience_years=1), job(min_experience_years=2))
        self.assertFalse(result.eligibility["experience_ok"])
        self.assertEqual(result.breakdown["experience"], 7.5)

    def test_rank_jobs_orders_best_first(self):
        weak = job(title="Java Dev", required_skills=["Java", "Kafka"], location="Pune")
        ranked = rank_jobs(profile(), [weak, job()])
        self.assertEqual(ranked[0][0].title, "Software Engineer")
        self.assertGreater(ranked[0][1].score, ranked[1][1].score)

    def test_scoring_is_deterministic(self):
        self.assertEqual(
            score_job(profile(), job()).to_dict(),
            score_job(profile(), job()).to_dict(),
        )


if __name__ == "__main__":
    unittest.main()
