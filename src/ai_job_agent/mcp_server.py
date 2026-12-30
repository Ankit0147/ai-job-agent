"""MCP server over stdio (JSON-RPC 2.0), standard library only.

This implements a deliberately small, honest subset of the Model Context
Protocol so any MCP-capable client (an IDE assistant, another agent) can
call this job agent as tools:

Supported:
    * ``initialize``            — capability handshake
    * ``notifications/initialized`` — accepted, no response (per JSON-RPC)
    * ``ping``
    * ``tools/list``            — tool names, descriptions, input schemas
    * ``tools/call``            — ``score_job``, ``remember_preference``,
                                  ``list_applications``, ``recall``

Not implemented (documented, not hidden): resources, prompts, sampling,
roots, elicitation, and the streamable-HTTP transport. Framing is
newline-delimited JSON on stdio, which is the stdio transport MCP uses.

There is intentionally no ``apply`` tool: the human-in-the-loop rule
means an MCP client can score, remember, and recall, but can never
submit an application through this server.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from .memory import AgentMemory
from .models import CandidateProfile, JobDescription
from .scoring import score_job

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "ai-job-agent", "version": "0.1.0"}

_PROFILE_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "headline": {"type": "string"},
        "skills": {"type": "array", "items": {"type": "string"}},
        "experience_years": {"type": "number"},
        "graduation_year": {"type": ["integer", "null"]},
        "preferred_locations": {"type": "array", "items": {"type": "string"}},
        "remote_ok": {"type": "boolean"},
        "willing_to_relocate": {"type": "boolean"},
    },
    "required": ["name"],
}

_JOB_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "company": {"type": "string"},
        "location": {"type": "string"},
        "remote": {"type": "boolean"},
        "description": {"type": "string"},
        "required_skills": {"type": "array", "items": {"type": "string"}},
        "preferred_skills": {"type": "array", "items": {"type": "string"}},
        "min_experience_years": {"type": "number"},
        "eligible_graduation_years": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["title"],
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "score_job",
        "description": (
            "Score a job description against a candidate profile. Returns a "
            "0-100 deterministic fit score, matched/missing skills, "
            "eligibility flags, and an explanation. If 'profile' is omitted, "
            "the profile stored via remember_preference(key='profile') is "
            "used. The scored job is remembered in agent memory."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job": _JOB_SCHEMA,
                "profile": _PROFILE_SCHEMA,
            },
            "required": ["job"],
        },
    },
    {
        "name": "remember_preference",
        "description": "Persist a candidate preference in agent memory across sessions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "value": {},
            },
            "required": ["key", "value"],
        },
    },
    {
        "name": "list_applications",
        "description": (
            "List human-approved application drafts and their status history. "
            "Read-only: this server never submits applications."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": [
                        "ready_to_apply", "applied", "interviewing",
                        "offer", "rejected", "withdrawn",
                    ],
                }
            },
        },
    },
    {
        "name": "recall",
        "description": (
            "Recall agent memory: preferences, previously scored jobs, and "
            "applications matching an optional search query."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
        },
    },
]


class ToolError(Exception):
    """A tool-level failure, reported as an MCP tool result with isError."""


class JobAgentTools:
    """Tool handlers, separated from protocol framing so both are testable."""

    def __init__(self, memory: AgentMemory) -> None:
        self.memory = memory

    def call(self, name: str, arguments: dict[str, Any] | None) -> dict[str, Any]:
        args = arguments or {}
        handlers = {
            "score_job": self._score_job,
            "remember_preference": self._remember_preference,
            "list_applications": self._list_applications,
            "recall": self._recall,
        }
        if name not in handlers:
            raise ToolError(f"unknown tool: {name}")
        return handlers[name](args)

    def _score_job(self, args: dict[str, Any]) -> dict[str, Any]:
        if "job" not in args:
            raise ToolError("score_job requires a 'job' object")
        profile_data = args.get("profile")
        if profile_data is None:
            profile_data = self.memory.get_preference("profile")
        if not isinstance(profile_data, dict):
            raise ToolError(
                "no profile supplied and none stored; pass 'profile' or "
                "remember_preference(key='profile', value={...}) first"
            )
        try:
            profile = CandidateProfile.from_dict(profile_data)
            job = JobDescription.from_dict(args["job"])
        except (ValueError, TypeError) as exc:
            raise ToolError(str(exc)) from exc
        result = score_job(profile, job)
        job_id = self.memory.record_scored_job(job, result)
        payload = result.to_dict()
        payload["memory_job_id"] = job_id
        return payload

    def _remember_preference(self, args: dict[str, Any]) -> dict[str, Any]:
        if "key" not in args or "value" not in args:
            raise ToolError("remember_preference requires 'key' and 'value'")
        try:
            return self.memory.remember_preference(str(args["key"]), args["value"])
        except ValueError as exc:
            raise ToolError(str(exc)) from exc

    def _list_applications(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            applications = self.memory.list_applications(args.get("status"))
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        return {"applications": applications}

    def _recall(self, args: dict[str, Any]) -> dict[str, Any]:
        return self.memory.recall(str(args.get("query", "")))


def _result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def handle_message(message: Any, tools: JobAgentTools) -> dict[str, Any] | None:
    """Handle one decoded JSON-RPC message; ``None`` means no response."""
    if not isinstance(message, dict):
        return _error(None, -32600, "Invalid Request: expected a JSON object")
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "initialize":
        return _result(
            request_id,
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        )
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        if not name:
            return _error(request_id, -32602, "Invalid params: tools/call needs 'name'")
        try:
            payload = tools.call(str(name), params.get("arguments"))
        except ToolError as exc:
            return _result(
                request_id,
                {
                    "content": [{"type": "text", "text": str(exc)}],
                    "isError": True,
                },
            )
        return _result(
            request_id,
            {
                "content": [
                    {"type": "text", "text": json.dumps(payload, indent=2)}
                ],
                "structuredContent": payload,
                "isError": False,
            },
        )
    if request_id is None:  # unknown notification: ignore, per JSON-RPC
        return None
    return _error(request_id, -32601, f"Method not found: {method}")


def serve_stdio(
    memory: AgentMemory,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    """Run the newline-delimited JSON-RPC loop until stdin closes."""
    source = stdin if stdin is not None else sys.stdin
    sink = stdout if stdout is not None else sys.stdout
    tools = JobAgentTools(memory)
    for line in source:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response: dict[str, Any] | None = _error(None, -32700, "Parse error")
        else:
            response = handle_message(message, tools)
        if response is not None:
            sink.write(json.dumps(response) + "\n")
            sink.flush()
