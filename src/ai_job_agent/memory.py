"""Persistent agent memory backed by SQLite (standard library only).

The agent remembers, across sessions:

* candidate preferences (key/value, e.g. ``preferred_locations``),
* every job it has scored, with the score and skill gaps,
* application drafts and their status history.

All SQL lives in this repository layer; callers work with plain dicts.
The database file is created on first use. Nothing here touches the
network, and no application is ever submitted by this code — statuses
only record what the human decided.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import JobDescription, ScoreResult

APPLICATION_STATUSES = (
    "ready_to_apply",  # human approved the draft; not yet submitted
    "applied",  # human submitted it themselves and told the agent
    "interviewing",
    "offer",
    "rejected",
    "withdrawn",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS preferences (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scored_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL,
    eligible INTEGER NOT NULL,
    matched_skills TEXT NOT NULL,
    missing_skills TEXT NOT NULL,
    job_json TEXT NOT NULL,
    scored_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER REFERENCES scored_jobs(id),
    title TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    draft TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS application_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    application_id INTEGER NOT NULL REFERENCES applications(id),
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def job_fingerprint(job: JobDescription) -> str:
    """Stable identity for a posting so re-scoring updates, not duplicates."""
    raw = "|".join(
        [job.title.strip().lower(), job.company.strip().lower(),
         job.location.strip().lower(), job.description.strip().lower()]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class AgentMemory:
    """Repository over the agent's SQLite memory store."""

    def __init__(self, db_path: str | Path = "agent_memory.sqlite3") -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "AgentMemory":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- preferences -----------------------------------------------------
    def remember_preference(self, key: str, value: Any) -> dict[str, Any]:
        if not key.strip():
            raise ValueError("preference key must not be empty")
        stored = value if isinstance(value, str) else json.dumps(value)
        self._conn.execute(
            "INSERT INTO preferences(key, value, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
            "updated_at=excluded.updated_at",
            (key.strip(), stored, _now()),
        )
        self._conn.commit()
        return {"key": key.strip(), "value": value}

    def get_preference(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute(
            "SELECT value FROM preferences WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (json.JSONDecodeError, TypeError):
            return row["value"]

    def list_preferences(self) -> dict[str, Any]:
        rows = self._conn.execute(
            "SELECT key FROM preferences ORDER BY key"
        ).fetchall()
        return {row["key"]: self.get_preference(row["key"]) for row in rows}

    # -- scored jobs -----------------------------------------------------
    def record_scored_job(self, job: JobDescription, result: ScoreResult) -> int:
        cursor = self._conn.execute(
            "INSERT INTO scored_jobs(fingerprint, title, company, location, score, "
            "eligible, matched_skills, missing_skills, job_json, scored_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(fingerprint) DO UPDATE SET score=excluded.score, "
            "eligible=excluded.eligible, matched_skills=excluded.matched_skills, "
            "missing_skills=excluded.missing_skills, scored_at=excluded.scored_at",
            (
                job_fingerprint(job), job.title, job.company, job.location,
                result.score, int(result.eligible),
                json.dumps(result.matched_skills),
                json.dumps(result.missing_skills),
                json.dumps(job.to_dict()), _now(),
            ),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT id FROM scored_jobs WHERE fingerprint = ?",
            (job_fingerprint(job),),
        ).fetchone()
        return int(row["id"]) if row else int(cursor.lastrowid or 0)

    def list_scored_jobs(
        self, min_score: float = 0.0, limit: int = 50
    ) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM scored_jobs WHERE score >= ? "
            "ORDER BY score DESC, scored_at DESC LIMIT ?",
            (min_score, limit),
        ).fetchall()
        return [self._scored_job_row(row) for row in rows]

    @staticmethod
    def _scored_job_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "company": row["company"],
            "location": row["location"],
            "score": row["score"],
            "eligible": bool(row["eligible"]),
            "matched_skills": json.loads(row["matched_skills"]),
            "missing_skills": json.loads(row["missing_skills"]),
            "scored_at": row["scored_at"],
        }

    # -- applications (human-approved drafts only) -----------------------
    def save_approved_draft(
        self, job: JobDescription, draft: str, job_id: int | None = None
    ) -> dict[str, Any]:
        """Persist a draft the human explicitly approved.

        This is only called after the approval gate; the status is
        ``ready_to_apply``, never ``applied`` — submitting stays human.
        """
        now = _now()
        cursor = self._conn.execute(
            "INSERT INTO applications(job_id, title, company, status, draft, "
            "created_at, updated_at) VALUES(?, ?, ?, 'ready_to_apply', ?, ?, ?)",
            (job_id, job.title, job.company, draft, now, now),
        )
        application_id = int(cursor.lastrowid or 0)
        self._conn.execute(
            "INSERT INTO application_events(application_id, status, note, created_at) "
            "VALUES(?, 'ready_to_apply', 'Draft approved by human; not submitted.', ?)",
            (application_id, now),
        )
        self._conn.commit()
        return self.get_application(application_id)

    def update_application_status(
        self, application_id: int, status: str, note: str = ""
    ) -> dict[str, Any]:
        if status not in APPLICATION_STATUSES:
            raise ValueError(
                f"status must be one of {APPLICATION_STATUSES}, got {status!r}"
            )
        if self.get_application(application_id) is None:
            raise KeyError(f"no application with id {application_id}")
        now = _now()
        self._conn.execute(
            "UPDATE applications SET status = ?, updated_at = ? WHERE id = ?",
            (status, now, application_id),
        )
        self._conn.execute(
            "INSERT INTO application_events(application_id, status, note, created_at) "
            "VALUES(?, ?, ?, ?)",
            (application_id, status, note, now),
        )
        self._conn.commit()
        return self.get_application(application_id)

    def get_application(self, application_id: int) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT * FROM applications WHERE id = ?", (application_id,)
        ).fetchone()
        if row is None:
            return None
        events = self._conn.execute(
            "SELECT status, note, created_at FROM application_events "
            "WHERE application_id = ? ORDER BY id",
            (application_id,),
        ).fetchall()
        return {
            "id": row["id"],
            "job_id": row["job_id"],
            "title": row["title"],
            "company": row["company"],
            "status": row["status"],
            "draft": row["draft"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "history": [dict(event) for event in events],
        }

    def list_applications(self, status: str | None = None) -> list[dict[str, Any]]:
        if status is not None and status not in APPLICATION_STATUSES:
            raise ValueError(
                f"status must be one of {APPLICATION_STATUSES}, got {status!r}"
            )
        query = "SELECT id FROM applications"
        params: tuple[Any, ...] = ()
        if status:
            query += " WHERE status = ?"
            params = (status,)
        query += " ORDER BY updated_at DESC, id DESC"
        rows = self._conn.execute(query, params).fetchall()
        return [self.get_application(int(row["id"])) for row in rows]  # type: ignore[misc]

    # -- recall ----------------------------------------------------------
    def recall(self, query: str = "", limit: int = 20) -> dict[str, Any]:
        """Search remembered preferences, scored jobs, and applications.

        An empty query returns the most recent memory of each kind, which
        is what an agent needs to rebuild context at session start.
        """
        needle = f"%{query.strip().lower()}%"
        preferences = {
            key: value
            for key, value in self.list_preferences().items()
            if not query or query.lower() in key.lower()
            or query.lower() in str(value).lower()
        }
        job_rows = self._conn.execute(
            "SELECT * FROM scored_jobs WHERE lower(title) LIKE ? "
            "OR lower(company) LIKE ? OR lower(matched_skills) LIKE ? "
            "OR lower(missing_skills) LIKE ? "
            "ORDER BY score DESC LIMIT ?",
            (needle, needle, needle, needle, limit),
        ).fetchall()
        app_rows = self._conn.execute(
            "SELECT id FROM applications WHERE lower(title) LIKE ? "
            "OR lower(company) LIKE ? OR lower(status) LIKE ? "
            "ORDER BY updated_at DESC LIMIT ?",
            (needle, needle, needle, limit),
        ).fetchall()
        return {
            "preferences": preferences,
            "scored_jobs": [self._scored_job_row(row) for row in job_rows],
            "applications": [
                self.get_application(int(row["id"])) for row in app_rows
            ],
        }
