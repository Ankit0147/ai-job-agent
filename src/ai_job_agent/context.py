"""Token-economy context builder.

When an LLM *is* used (optionally — see ``llm.py``), sending the whole
profile, job post, and agent memory on every call wastes tokens and money.
This module assembles a prompt context from priority-ordered sections and
truncates the lowest-priority content first so the result always fits a
caller-supplied token budget.

Token counting is an approximation (~4 characters per token, the usual
rule of thumb for English). It is deliberately conservative enough for
budgeting, but it is not a model-specific tokenizer — that trade-off is
documented in the README.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .models import CandidateProfile, JobDescription, ScoreResult

CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


@dataclass
class ContextBundle:
    text: str
    estimated_tokens: int
    token_budget: int
    included_sections: list[str]
    truncated_sections: list[str]

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "estimated_tokens": self.estimated_tokens,
            "token_budget": self.token_budget,
            "included_sections": self.included_sections,
            "truncated_sections": self.truncated_sections,
        }


def _sections(
    profile: CandidateProfile,
    job: JobDescription,
    result: ScoreResult | None,
    memories: dict | None,
) -> list[tuple[int, str, str]]:
    """(priority, name, body); lower priority number = keep first."""
    sections: list[tuple[int, str, str]] = [
        (
            1,
            "instructions",
            "You are a job-search assistant. Use only the facts below. "
            "Never invent experience. The human approves every application.",
        ),
        (
            2,
            "candidate",
            f"Candidate: {profile.name} — {profile.headline}\n"
            f"Skills: {', '.join(profile.skills)}\n"
            f"Experience: {profile.experience_years:g} years; "
            f"graduation year: {profile.graduation_year}; "
            f"preferred locations: {', '.join(profile.preferred_locations)}; "
            f"remote ok: {profile.remote_ok}; "
            f"willing to relocate: {profile.willing_to_relocate}.",
        ),
        (
            3,
            "job",
            f"Job: {job.title} at {job.company} ({job.location}"
            f"{', remote' if job.remote else ''})\n"
            f"Required skills: {', '.join(job.required_skills) or 'see description'}\n"
            f"Preferred skills: {', '.join(job.preferred_skills) or 'none stated'}\n"
            f"Minimum experience: {job.min_experience_years:g} years.",
        ),
    ]
    if result is not None:
        sections.append(
            (
                4,
                "score",
                f"Deterministic fit score: {result.score}/100. "
                f"Matched: {', '.join(result.matched_skills) or 'none'}. "
                f"Missing: {', '.join(result.missing_skills) or 'none'}. "
                f"Eligible: {result.eligible}.",
            )
        )
    if memories:
        lines = []
        for key, value in memories.get("preferences", {}).items():
            lines.append(f"Preference {key}: {value}")
        for past in memories.get("scored_jobs", [])[:5]:
            lines.append(
                f"Previously scored: {past['title']} at {past['company']} "
                f"({past['score']}/100)."
            )
        for app in memories.get("applications", [])[:5]:
            lines.append(
                f"Application: {app['title']} at {app['company']} — {app['status']}."
            )
        if lines:
            sections.append((5, "memory", "Agent memory:\n" + "\n".join(lines)))
    if job.description:
        sections.append((6, "job_description", "Full job description:\n" + job.description))
    extra = []
    if profile.summary:
        extra.append("Summary: " + profile.summary)
    if profile.projects:
        extra.append("Projects:\n" + "\n".join(f"- {p}" for p in profile.projects))
    if extra:
        sections.append((7, "candidate_detail", "\n".join(extra)))
    return sorted(sections)


def build_context(
    profile: CandidateProfile,
    job: JobDescription,
    result: ScoreResult | None = None,
    memories: dict | None = None,
    token_budget: int = 800,
) -> ContextBundle:
    """Build a context that fits ``token_budget`` estimated tokens.

    Sections are added in priority order. A section that does not fully
    fit is truncated to the remaining budget (with an ellipsis marker)
    and every lower-priority section is dropped, so high-value facts —
    instructions, candidate core, job core — survive longest.
    """
    if token_budget < 1:
        raise ValueError("token_budget must be at least 1")
    max_chars = token_budget * CHARS_PER_TOKEN

    parts: list[str] = []
    included: list[str] = []
    truncated: list[str] = []
    used = 0
    for _priority, name, body in _sections(profile, job, result, memories):
        block = f"[{name}]\n{body}"
        separator = 2 if parts else 0  # "\n\n" between blocks
        if used + separator + len(block) <= max_chars:
            parts.append(block)
            included.append(name)
            used += separator + len(block)
            continue
        remaining = max_chars - used - separator
        if remaining > 40:  # only keep a truncated stub if it says something
            stub = block[: remaining - 1].rstrip() + "…"
            parts.append(stub)
            # Partially present: reported under truncated_sections only,
            # so included_sections always means "present in full".
            truncated.append(name)
            used += separator + len(stub)
        else:
            truncated.append(name)
        # Everything after the first overflow is lower priority, so stop
        # adding content; unreached sections are recorded as truncated
        # below.
        break

    # Record sections never reached because of the break above.
    all_names = [name for _p, name, _b in _sections(profile, job, result, memories)]
    for name in all_names:
        if name not in included and name not in truncated:
            truncated.append(name)

    text = "\n\n".join(parts)
    # Final hard guarantee, even for tiny budgets.
    if len(text) > max_chars:
        text = text[:max_chars]
    return ContextBundle(
        text=text,
        estimated_tokens=estimate_tokens(text),
        token_budget=token_budget,
        included_sections=included,
        truncated_sections=truncated,
    )
