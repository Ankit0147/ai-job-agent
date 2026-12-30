"""Command-line interface.

Human-in-the-loop rule enforced here: the ``demo`` (and any draft flow)
shows the shortlist and the draft first, and only saves the draft —
as ``ready_to_apply``, never ``applied`` — after explicit approval via
an interactive ``y`` answer or the ``--approve`` flag. Nothing in this
CLI submits an application anywhere.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .context import build_context
from .drafts import build_application_draft, build_shortlist
from .mcp_server import serve_stdio
from .memory import AgentMemory
from .models import CandidateProfile, JobDescription
from .scoring import rank_jobs, score_job

_DEFAULT_DB = os.environ.get("AI_JOB_AGENT_DB", "agent_memory.sqlite3")


def _data_dir() -> Path:
    """Locate the bundled sample data in a checkout or an install."""
    candidates = [
        Path(__file__).resolve().parent / "sample_data",  # packaged copy
        Path(__file__).resolve().parents[2] / "data",  # repo checkout
        Path.cwd() / "data",
    ]
    for candidate in candidates:
        if (candidate / "sample_profile.json").exists():
            return candidate
    return candidates[0]


def _load_json(path: str) -> object:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _load_profile(path: str | None) -> CandidateProfile:
    source = path or str(_data_dir() / "sample_profile.json")
    return CandidateProfile.from_dict(_load_json(source))  # type: ignore[arg-type]


def _load_jobs(path: str | None) -> list[JobDescription]:
    source = path or str(_data_dir() / "sample_jobs.json")
    data = _load_json(source)
    if isinstance(data, dict):
        data = [data]
    return [JobDescription.from_dict(item) for item in data]  # type: ignore[union-attr]


def _print_score(job: JobDescription, result) -> None:
    print(f"\n{job.title} at {job.company or 'unknown company'} — {result.score}/100")
    print(f"  matched: {', '.join(result.matched_skills) or 'none'}")
    print(f"  missing: {', '.join(result.missing_skills) or 'none'}")
    print(f"  eligible: {result.eligible}  flags: {result.eligibility}")
    for line in result.explanation:
        print(f"  - {line}")


def cmd_demo(args: argparse.Namespace) -> int:
    profile = _load_profile(args.profile)
    jobs = _load_jobs(args.jobs)
    print("AI Job Agent demo — SAMPLE profile and SAMPLE job postings.")
    print(f"Candidate: {profile.name} ({profile.headline})")

    ranked = rank_jobs(profile, jobs)
    with AgentMemory(args.db) as memory:
        memory.remember_preference("preferred_locations", profile.preferred_locations)
        memory.remember_preference("remote_ok", profile.remote_ok)
        job_ids = {}
        for job, result in ranked:
            _print_score(job, result)
            job_ids[job.title] = memory.record_scored_job(job, result)

        print("\n" + build_shortlist(ranked))

        best_job, best_result = ranked[0]
        draft = build_application_draft(profile, best_job, best_result)
        print("\n--- Draft for the top match (not submitted) ---")
        print(draft)
        print("--- End of draft ---")

        approved = args.approve
        if not approved and sys.stdin.isatty():
            answer = input(
                "\nApprove saving this draft as ready_to_apply? [y/N] "
            ).strip().lower()
            approved = answer in ("y", "yes")
        if approved:
            saved = memory.save_approved_draft(
                best_job, draft, job_id=job_ids.get(best_job.title)
            )
            print(
                f"\nApproved by human. Draft saved as application "
                f"#{saved['id']} with status '{saved['status']}'. "
                "Nothing was submitted — apply yourself on the employer's site."
            )
        else:
            print(
                "\nNot approved: draft was NOT saved. Re-run with --approve "
                "or answer 'y' at the prompt to save it as ready_to_apply."
            )
        recall = memory.recall()
        print(
            f"\nAgent memory now holds {len(recall['scored_jobs'])} scored "
            f"job(s), {len(recall['applications'])} application(s), "
            f"preferences: {sorted(recall['preferences'])}."
        )
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    profile = _load_profile(args.profile)
    jobs = _load_jobs(args.job)
    with AgentMemory(args.db) as memory:
        for job in jobs:
            result = score_job(profile, job)
            memory.record_scored_job(job, result)
            print(json.dumps(result.to_dict(), indent=2))
    return 0


def cmd_remember(args: argparse.Namespace) -> int:
    try:
        value: object = json.loads(args.value)
    except json.JSONDecodeError:
        value = args.value
    with AgentMemory(args.db) as memory:
        print(json.dumps(memory.remember_preference(args.key, value), indent=2))
    return 0


def cmd_recall(args: argparse.Namespace) -> int:
    with AgentMemory(args.db) as memory:
        print(json.dumps(memory.recall(args.query), indent=2, default=str))
    return 0


def cmd_applications(args: argparse.Namespace) -> int:
    with AgentMemory(args.db) as memory:
        print(
            json.dumps(
                {"applications": memory.list_applications(args.status)},
                indent=2,
                default=str,
            )
        )
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    profile = _load_profile(args.profile)
    job = _load_jobs(args.job)[0]
    result = score_job(profile, job)
    with AgentMemory(args.db) as memory:
        bundle = build_context(
            profile, job, result, memory.recall(), token_budget=args.budget
        )
    print(bundle.text)
    print(
        f"\n[estimated tokens: {bundle.estimated_tokens}/{bundle.token_budget}; "
        f"included: {bundle.included_sections}; "
        f"truncated: {bundle.truncated_sections}]"
    )
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    with AgentMemory(args.db) as memory:
        serve_stdio(memory)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-job-agent",
        description=(
            "Human-in-the-loop AI job-search agent: deterministic scoring, "
            "persistent memory, token-budgeted context, MCP server. "
            "Never auto-applies."
        ),
    )
    parser.add_argument("--db", default=_DEFAULT_DB, help="SQLite memory file")
    sub = parser.add_subparsers(dest="command", required=True)

    demo = sub.add_parser("demo", help="score sample jobs, shortlist, draft + approval gate")
    demo.add_argument("--profile", help="profile JSON (default: bundled sample)")
    demo.add_argument("--jobs", help="jobs JSON list (default: bundled samples)")
    demo.add_argument(
        "--approve",
        action="store_true",
        help="explicit human approval: save the top draft as ready_to_apply",
    )
    demo.set_defaults(func=cmd_demo)

    score = sub.add_parser("score", help="score job JSON against a profile")
    score.add_argument("--profile", help="profile JSON (default: bundled sample)")
    score.add_argument("--job", required=True, help="job JSON object or list")
    score.set_defaults(func=cmd_score)

    remember = sub.add_parser("remember", help="store a preference in agent memory")
    remember.add_argument("--key", required=True)
    remember.add_argument("--value", required=True, help="string or JSON value")
    remember.set_defaults(func=cmd_remember)

    recall = sub.add_parser("recall", help="recall preferences/jobs/applications")
    recall.add_argument("--query", default="")
    recall.set_defaults(func=cmd_recall)

    applications = sub.add_parser("applications", help="list approved drafts + status")
    applications.add_argument("--status", default=None)
    applications.set_defaults(func=cmd_applications)

    context = sub.add_parser("context", help="build a token-budgeted prompt context")
    context.add_argument("--profile", help="profile JSON (default: bundled sample)")
    context.add_argument("--job", required=True)
    context.add_argument("--budget", type=int, default=800)
    context.set_defaults(func=cmd_context)

    mcp = sub.add_parser("mcp", help="serve MCP tools over stdio JSON-RPC")
    mcp.set_defaults(func=cmd_mcp)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
