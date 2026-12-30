"""AI Job Agent — a human-in-the-loop job-search agent.

Deterministic job-fit scoring, persistent SQLite agent memory,
token-budgeted context building, and an MCP (stdio JSON-RPC) server.
Standard library only; runs offline with no API key.
"""

from .context import ContextBundle, build_context, estimate_tokens
from .drafts import build_application_draft, build_shortlist
from .memory import AgentMemory
from .models import CandidateProfile, JobDescription, ScoreResult
from .scoring import extract_skills, normalize_skill, rank_jobs, score_job

__version__ = "0.1.0"

__all__ = [
    "AgentMemory",
    "CandidateProfile",
    "ContextBundle",
    "JobDescription",
    "ScoreResult",
    "build_application_draft",
    "build_context",
    "build_shortlist",
    "estimate_tokens",
    "extract_skills",
    "normalize_skill",
    "rank_jobs",
    "score_job",
    "__version__",
]
