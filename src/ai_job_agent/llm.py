"""Optional LLM interface.

The scoring core is deterministic and needs no API key. An LLM is only
ever an optional *explainer/drafter* on top of those facts. This module
defines the small interface such a client must satisfy and ships a
no-op implementation, so the whole project runs and tests offline.

To plug in a real provider, implement ``LLMClient`` with your SDK of
choice and pass it to ``explain_with_llm``; keep keys in environment
variables (see ``.env.example``) and never commit them.
"""

from __future__ import annotations

import os
from typing import Protocol, runtime_checkable

from .context import build_context
from .models import CandidateProfile, JobDescription, ScoreResult


@runtime_checkable
class LLMClient(Protocol):
    """Anything that can turn a prompt into text."""

    def generate(self, prompt: str) -> str:  # pragma: no cover - protocol
        ...


class DisabledLLM:
    """Default client: no network, no key, deterministic fallback."""

    def generate(self, prompt: str) -> str:
        raise RuntimeError(
            "No LLM configured. The deterministic explanation is used instead; "
            "set AI_JOB_AGENT_LLM=your-provider and supply an LLMClient to enable."
        )


def llm_from_env() -> LLMClient:
    """Return the configured client, or ``DisabledLLM`` when unset.

    Only the disabled path is bundled: provider SDKs are intentionally
    not a dependency of this project.
    """
    provider = os.environ.get("AI_JOB_AGENT_LLM", "").strip().lower()
    if provider in ("", "none", "disabled"):
        return DisabledLLM()
    raise RuntimeError(
        f"AI_JOB_AGENT_LLM={provider!r} is not bundled. Implement LLMClient "
        "for that provider and pass it in code; see llm.py docstring."
    )


def explain_with_llm(
    profile: CandidateProfile,
    job: JobDescription,
    result: ScoreResult,
    memories: dict | None = None,
    llm: LLMClient | None = None,
    token_budget: int = 800,
) -> str:
    """Return an LLM explanation if a client is given, else the rules text.

    The prompt is built by the token-budgeted context builder, so even
    the optional LLM path respects the token-economy design.
    """
    deterministic = " ".join(result.explanation)
    if llm is None or isinstance(llm, DisabledLLM):
        return deterministic
    bundle = build_context(profile, job, result, memories, token_budget)
    prompt = (
        bundle.text
        + "\n\nExplain this job fit in 3 short sentences for the candidate. "
        "Mention the biggest skill gap and one concrete next step."
    )
    return llm.generate(prompt).strip() or deterministic
