"""Deterministic, explainable job-fit scoring.

No LLM and no network are involved: the same profile + job always produce
the same score, which makes the result unit-testable and auditable. An LLM
may optionally *rephrase* the explanation (see ``llm.py``) but never
changes the numbers.

Weights (100 points total):
    required skills   55
    preferred skills  15
    experience        15
    location          15

When a job states no preferred skills, those 15 points are redistributed
to required skills so a perfect required-skill match is not capped at 85.
"""

from __future__ import annotations

import re

from .models import CandidateProfile, JobDescription, ScoreResult

# Canonical skill -> aliases seen on resumes / job posts. Extraction from
# free text only recognises skills in this vocabulary; skills explicitly
# listed in a job's required_skills are always honoured even if absent here.
SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    "python": ("python",),
    "javascript": ("javascript", "js"),
    "typescript": ("typescript", "ts"),
    "react": ("react", "react.js", "reactjs"),
    "node.js": ("node.js", "nodejs", "node"),
    "express": ("express", "express.js"),
    "rest apis": ("rest api", "rest apis", "restful"),
    "sql": ("sql",),
    "postgresql": ("postgresql", "postgres"),
    "mysql": ("mysql",),
    "mongodb": ("mongodb", "mongo"),
    "redis": ("redis",),
    "docker": ("docker",),
    "kubernetes": ("kubernetes", "k8s"),
    "aws": ("aws", "amazon web services"),
    "gcp": ("gcp", "google cloud"),
    "azure": ("azure",),
    "git": ("git",),
    "ci/cd": ("ci/cd", "github actions", "continuous integration"),
    "java": ("java",),
    "c++": ("c++",),
    "c#": ("c#",),
    "go": ("golang",),
    "html": ("html", "html5"),
    "css": ("css", "css3"),
    "tailwind css": ("tailwind css", "tailwind"),
    "next.js": ("next.js", "nextjs"),
    "django": ("django",),
    "flask": ("flask",),
    "fastapi": ("fastapi",),
    "spring boot": ("spring boot",),
    "machine learning": ("machine learning", "ml"),
    "deep learning": ("deep learning",),
    "nlp": ("nlp", "natural language processing"),
    "llms": ("llm", "llms", "large language models"),
    "rag": ("rag", "retrieval-augmented generation", "retrieval augmented generation"),
    "langchain": ("langchain",),
    "transformers": ("transformers", "transformer models"),
    "pytorch": ("pytorch",),
    "tensorflow": ("tensorflow",),
    "vector databases": ("vector database", "vector databases", "pinecone", "chromadb", "faiss"),
    "prompt engineering": ("prompt engineering",),
    "graphql": ("graphql",),
    "kafka": ("kafka",),
    "linux": ("linux",),
    "testing": ("unit testing", "pytest", "jest", "test-driven development", "tdd"),
    "data structures": ("data structures", "dsa", "algorithms"),
}

_ALIAS_TO_CANONICAL: dict[str, str] = {
    alias: canonical
    for canonical, aliases in SKILL_ALIASES.items()
    for alias in aliases
}


def normalize_skill(skill: str) -> str:
    """Map a free-form skill string to its canonical form."""
    cleaned = skill.strip().lower()
    return _ALIAS_TO_CANONICAL.get(cleaned, cleaned)


def extract_skills(text: str) -> list[str]:
    """Extract known skills from free text, in vocabulary order.

    Word-boundary matching avoids false hits such as "java" inside
    "javascript" or "go" inside "going" (bare "go" is deliberately not an
    alias; only "golang" is).
    """
    lowered = text.lower()
    found: list[str] = []
    for canonical, aliases in SKILL_ALIASES.items():
        for alias in aliases:
            pattern = r"(?<![a-z0-9+#.])" + re.escape(alias) + r"(?![a-z0-9+#])"
            if re.search(pattern, lowered):
                found.append(canonical)
                break
    return found


def _location_assessment(
    profile: CandidateProfile, job: JobDescription
) -> tuple[float, bool | None, bool, str]:
    """Return (points/15, location_ok, relocation_needed, note)."""
    if job.remote:
        if profile.remote_ok:
            return 15.0, True, False, "Role is remote and candidate accepts remote work."
        return 0.0, False, False, "Role is remote but candidate does not accept remote work."
    job_loc = job.location.strip().lower()
    if not job_loc:
        return 7.5, None, False, "Job location not stated; location fit unknown."
    preferred = [loc.strip().lower() for loc in profile.preferred_locations]
    if any(job_loc == loc or job_loc in loc or loc in job_loc for loc in preferred):
        return 15.0, True, False, f"Job location ({job.location}) matches a preferred location."
    if profile.willing_to_relocate:
        return 10.0, True, True, f"Job is in {job.location}; candidate is willing to relocate."
    return 0.0, False, True, f"Job is in {job.location} and candidate is not willing to relocate."


def score_job(profile: CandidateProfile, job: JobDescription) -> ScoreResult:
    candidate = {normalize_skill(s) for s in profile.skills}

    required = [normalize_skill(s) for s in job.required_skills]
    if not required:
        required = extract_skills(f"{job.title}\n{job.description}")
    # De-duplicate while preserving order.
    required = list(dict.fromkeys(required))
    preferred = list(
        dict.fromkeys(
            normalize_skill(s) for s in job.preferred_skills
        )
    )
    preferred = [s for s in preferred if s not in required]

    matched = [s for s in required if s in candidate]
    missing = [s for s in required if s not in candidate]
    matched_preferred = [s for s in preferred if s in candidate]

    required_weight = 55.0 if preferred else 70.0
    required_points = (
        required_weight * len(matched) / len(required) if required else required_weight
    )
    preferred_points = (
        15.0 * len(matched_preferred) / len(preferred) if preferred else 0.0
    )

    if job.min_experience_years <= 0:
        experience_points, experience_ok = 15.0, True
        experience_note = "No minimum experience stated."
    elif profile.experience_years >= job.min_experience_years:
        experience_points, experience_ok = 15.0, True
        experience_note = (
            f"Candidate has {profile.experience_years:g} years; "
            f"role asks for {job.min_experience_years:g}+."
        )
    else:
        ratio = profile.experience_years / job.min_experience_years
        experience_points, experience_ok = round(15.0 * ratio, 2), False
        experience_note = (
            f"Candidate has {profile.experience_years:g} years; "
            f"role asks for {job.min_experience_years:g}+."
        )

    location_points, location_ok, relocation_needed, location_note = (
        _location_assessment(profile, job)
    )

    if not job.eligible_graduation_years:
        graduation_ok: bool | None = None
        graduation_note = "Eligible graduation years not stated."
    elif profile.graduation_year is None:
        graduation_ok = None
        graduation_note = "Candidate graduation year unknown."
    elif profile.graduation_year in job.eligible_graduation_years:
        graduation_ok = True
        graduation_note = (
            f"Graduation year {profile.graduation_year} is in the eligible set "
            f"{job.eligible_graduation_years}."
        )
    else:
        graduation_ok = False
        graduation_note = (
            f"Graduation year {profile.graduation_year} is outside the eligible set "
            f"{job.eligible_graduation_years}."
        )

    breakdown = {
        "required_skills": round(required_points, 2),
        "preferred_skills": round(preferred_points, 2),
        "experience": round(experience_points, 2),
        "location": round(location_points, 2),
    }
    score = round(min(100.0, sum(breakdown.values())), 1)

    explanation = [
        f"Matched {len(matched)}/{len(required)} required skills"
        + (f": {', '.join(matched)}." if matched else "."),
    ]
    if missing:
        explanation.append(f"Missing required skills: {', '.join(missing)}.")
    if preferred:
        explanation.append(
            f"Matched {len(matched_preferred)}/{len(preferred)} preferred skills"
            + (f": {', '.join(matched_preferred)}." if matched_preferred else ".")
        )
    explanation += [experience_note, location_note, graduation_note]

    return ScoreResult(
        job_title=job.title,
        company=job.company,
        score=score,
        matched_skills=matched,
        missing_skills=missing,
        matched_preferred_skills=matched_preferred,
        eligibility={
            "location_ok": location_ok,
            "relocation_needed": relocation_needed,
            "graduation_ok": graduation_ok,
            "experience_ok": experience_ok,
        },
        explanation=explanation,
        breakdown=breakdown,
    )


def rank_jobs(
    profile: CandidateProfile, jobs: list[JobDescription]
) -> list[tuple[JobDescription, ScoreResult]]:
    """Score every job and return them best-first (stable for ties)."""
    scored = [(job, score_job(profile, job)) for job in jobs]
    return sorted(scored, key=lambda pair: pair[1].score, reverse=True)
