"""Human-in-the-loop application drafts.

The agent *prepares* a draft; it never submits anything. A draft is only
persisted after the human explicitly approves it (see ``cli.py``), and
even then its status is ``ready_to_apply`` — applying remains a human
action on the employer's site.
"""

from __future__ import annotations

from .models import CandidateProfile, JobDescription, ScoreResult


def build_application_draft(
    profile: CandidateProfile, job: JobDescription, result: ScoreResult
) -> str:
    matched = ", ".join(result.matched_skills) or "the skills listed in my profile"
    company = job.company or "your company"
    lines = [
        f"Application draft — {job.title} at {company}",
        f"Candidate: {profile.name} ({profile.headline})",
        f"Fit score (deterministic, for the candidate's own review): {result.score}/100",
        "",
        f"Dear {company} hiring team,",
        "",
        f"I am applying for the {job.title} role. My background matches the "
        f"role's core requirements in {matched}.",
    ]
    if profile.projects:
        lines += ["", "Relevant projects:"]
        lines += [f"- {project}" for project in profile.projects[:3]]
    if result.missing_skills:
        lines += [
            "",
            "[For the candidate's review before sending — skill gaps to be "
            f"honest about or address first: {', '.join(result.missing_skills)}.]",
        ]
    lines += [
        "",
        "[Human review required: personalise this draft, verify every claim, "
        "and submit it yourself. This agent never auto-applies.]",
    ]
    return "\n".join(lines)


def build_shortlist(
    ranked: list[tuple[JobDescription, ScoreResult]], limit: int = 5
) -> str:
    """Render a ranked shortlist the human can approve from."""
    if not ranked:
        return "No jobs to shortlist."
    lines = ["Shortlist (best fit first):"]
    for index, (job, result) in enumerate(ranked[:limit], start=1):
        flag = "eligible" if result.eligible else "check eligibility flags"
        lines.append(
            f"{index}. {job.title} at {job.company or 'unknown company'} "
            f"({job.location or 'location n/a'}) — {result.score}/100, {flag}; "
            f"missing: {', '.join(result.missing_skills) or 'none'}"
        )
    return "\n".join(lines)
