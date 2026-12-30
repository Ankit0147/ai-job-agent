"""Typed data models for profiles, jobs, and scoring results.

Plain dataclasses with ``from_dict``/``to_dict`` so the same shapes can be
loaded from JSON files, passed over the MCP wire, and stored in SQLite
without any third-party validation library.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class CandidateProfile:
    name: str
    headline: str = ""
    skills: list[str] = field(default_factory=list)
    experience_years: float = 0.0
    graduation_year: int | None = None
    preferred_locations: list[str] = field(default_factory=list)
    remote_ok: bool = True
    willing_to_relocate: bool = False
    summary: str = ""
    projects: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CandidateProfile":
        if not isinstance(data, dict) or not data.get("name"):
            raise ValueError("profile must be an object with a non-empty 'name'")
        return cls(
            name=str(data["name"]),
            headline=str(data.get("headline", "")),
            skills=[str(s) for s in data.get("skills", [])],
            experience_years=float(data.get("experience_years", 0)),
            graduation_year=(
                int(data["graduation_year"])
                if data.get("graduation_year") is not None
                else None
            ),
            preferred_locations=[str(s) for s in data.get("preferred_locations", [])],
            remote_ok=bool(data.get("remote_ok", True)),
            willing_to_relocate=bool(data.get("willing_to_relocate", False)),
            summary=str(data.get("summary", "")),
            projects=[str(s) for s in data.get("projects", [])],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class JobDescription:
    title: str
    company: str = ""
    location: str = ""
    remote: bool = False
    description: str = ""
    required_skills: list[str] = field(default_factory=list)
    preferred_skills: list[str] = field(default_factory=list)
    min_experience_years: float = 0.0
    eligible_graduation_years: list[int] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "JobDescription":
        if not isinstance(data, dict) or not data.get("title"):
            raise ValueError("job must be an object with a non-empty 'title'")
        return cls(
            title=str(data["title"]),
            company=str(data.get("company", "")),
            location=str(data.get("location", "")),
            remote=bool(data.get("remote", False)),
            description=str(data.get("description", "")),
            required_skills=[str(s) for s in data.get("required_skills", [])],
            preferred_skills=[str(s) for s in data.get("preferred_skills", [])],
            min_experience_years=float(data.get("min_experience_years", 0)),
            eligible_graduation_years=[
                int(y) for y in data.get("eligible_graduation_years", [])
            ],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScoreResult:
    job_title: str
    company: str
    score: float  # 0..100, one decimal
    matched_skills: list[str]
    missing_skills: list[str]
    matched_preferred_skills: list[str]
    eligibility: dict[str, bool | None]  # None = not stated / cannot tell
    explanation: list[str]
    breakdown: dict[str, float]  # component -> points earned

    @property
    def eligible(self) -> bool:
        """False only when a known hard flag fails; unknowns do not block.

        ``relocation_needed`` is informational, not a hard flag, so it is
        excluded here.
        """
        hard_flags = ("location_ok", "graduation_ok", "experience_ok")
        return all(self.eligibility.get(flag) is not False for flag in hard_flags)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["eligible"] = self.eligible
        return data
