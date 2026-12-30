# AI Job Agent

A **human-in-the-loop AI job-search agent** in pure Python (standard library
only — no dependencies, no API key, runs fully offline).

It scores job descriptions against a candidate profile, remembers
preferences / scored jobs / application history across sessions, builds
token-budgeted prompt context, and exposes itself as an **MCP server** so
other agents and IDE assistants can call it as tools. It prepares a
shortlist and an application draft — and then stops. **It never
auto-applies:** a draft is only saved after the human explicitly approves
it, and submitting always stays with the human.

Built by [Edla Ankit](https://github.com/Ankit0147), final-year B.Tech CSE
student (Hyderabad) working in full-stack development and AI/GenAI.

## Why this project

Job hunting is exactly the kind of long-running, stateful workflow agents
are good at — but only if the human stays in control of the irreversible
step (applying). This project is an original implementation in four
current agent-engineering categories:

| Category | How it shows up here |
| --- | --- |
| **Agent memory / context persistence** | SQLite-backed memory of preferences, scored jobs, and application status history, with recall queries across sessions (`memory.py`) |
| **MCP servers** | The agent is callable as MCP tools (`score_job`, `remember_preference`, `list_applications`, `recall`) over stdio JSON-RPC (`mcp_server.py`) |
| **Token economy** | A context builder that compresses profile + job + memory into a priority-ordered, token-budgeted prompt, truncating low-value sections first (`context.py`) |
| **Human-in-the-loop vertical agent** | Deterministic, explainable fit scoring + shortlist + draft, gated by explicit human approval (`scoring.py`, `drafts.py`, `cli.py`) |

No trending repository was cloned or copied; this is written from scratch
against the public MCP/JSON-RPC concepts. Sample data is labelled as
sample data everywhere it appears.

## Architecture

```mermaid
flowchart TD
    CLI["CLI (cli.py)<br/>demo · score · remember · recall · context · mcp"]
    MCP["MCP server (mcp_server.py)<br/>stdio JSON-RPC: initialize / tools/list / tools/call"]
    SCORE["Scoring core (scoring.py)<br/>deterministic, explainable, no LLM"]
    MEM["Agent memory (memory.py)<br/>SQLite: preferences, scored jobs,<br/>applications + status history"]
    CTX["Context builder (context.py)<br/>priority sections, token budget"]
    DRAFT["Drafts (drafts.py)<br/>shortlist + application draft"]
    LLM["Optional LLM (llm.py)<br/>interface only; disabled by default"]
    HUMAN{{"Human approval gate<br/>draft saved only on explicit approval"}}

    CLI --> SCORE
    CLI --> MEM
    CLI --> CTX
    CLI --> DRAFT
    MCP --> SCORE
    MCP --> MEM
    DRAFT --> HUMAN
    HUMAN -->|"approved: ready_to_apply"| MEM
    CTX -.-> LLM
    SCORE -.->|"facts, never overridden"| LLM
```

Design rule: the LLM (if one is ever plugged in) may *explain* the
deterministic result, but it never changes a score and never touches the
approval gate.

## Features

- **Explainable scoring (0–100)** — required skills (55 pts), preferred
  skills (15), experience (15), location (15). Returns matched skills,
  missing skills, eligibility flags (`location_ok`, `relocation_needed`,
  `graduation_ok`, `experience_ok` — `null` when the posting doesn't say),
  a per-component breakdown, and a plain-English explanation. Skill
  aliases are normalised (`React.js` → `react`, `JS` → `javascript`), and
  required skills are extracted from free-text descriptions when a posting
  doesn't list them (word-boundary matching, so `java` never matches
  inside `javascript`).
- **Persistent agent memory** — SQLite via `sqlite3`, behind a clean
  repository layer. Re-scoring the same posting updates it instead of
  duplicating it (content fingerprint). Application status changes are
  kept as an event history.
- **Token-economy context builder** — sections are priority-ordered
  (instructions → candidate core → job core → score → memory → full JD →
  candidate detail) and truncated lowest-priority-first so the estimated
  token count always fits the budget. Tests prove the budget at six
  different sizes.
- **MCP server** — newline-delimited JSON-RPC 2.0 on stdio implementing
  `initialize`, `notifications/initialized`, `ping`, `tools/list`, and
  `tools/call` with JSON-Schema input definitions. There is deliberately
  **no apply tool**.
- **Approval gate** — the demo shows the shortlist and draft, then saves
  the draft as `ready_to_apply` only on an interactive `y` or `--approve`.
  Non-interactive runs without the flag save nothing.
- **Optional LLM interface** — a small `LLMClient` protocol; the bundled
  default is disabled, so everything runs and tests offline with no key.

## Quick start

Requires Python 3.10+. No dependencies to install.

```bash
git clone https://github.com/Ankit0147/ai-job-agent.git
cd ai-job-agent

# Run the demo on the labelled sample profile/jobs (approval gate closed):
PYTHONPATH=src python3 -m ai_job_agent demo

# Same, but explicitly approve saving the top draft:
PYTHONPATH=src python3 -m ai_job_agent demo --approve

# Or install it (still zero runtime dependencies):
pip install .
ai-job-agent demo
```

Memory is stored in `agent_memory.sqlite3` in the working directory
(override with `--db PATH` before the subcommand, or `AI_JOB_AGENT_DB`).

### Actual demo output (sample data, `--approve`)

```text
AI Job Agent demo — SAMPLE profile and SAMPLE job postings.
Candidate: Sample Candidate (Final-year B.Tech CSE student, full-stack + AI/GenAI)

Software Engineer Intern (Full-Stack + AI) at SampleTech Hyderabad — 96.2/100
  matched: python, javascript, react, node.js, rest apis, sql, git
  missing: none
  eligible: True  flags: {'location_ok': True, 'relocation_needed': False, 'graduation_ok': True, 'experience_ok': True}
  - Matched 7/7 required skills: python, javascript, react, node.js, rest apis, sql, git.
  - Matched 3/4 preferred skills: llms, rag, langchain.
  - No minimum experience stated.
  - Job location (Hyderabad) matches a preferred location.
  - Graduation year 2027 is in the eligible set [2026, 2027].

GenAI Engineer at Sample AI Labs — 47.5/100
  matched: python, llms, rag
  missing: vector databases, fastapi, docker
  eligible: False  flags: {..., 'experience_ok': False}
  ...

Shortlist (best fit first):
1. Software Engineer Intern (Full-Stack + AI) at SampleTech Hyderabad (Hyderabad) — 96.2/100, eligible; missing: none
2. GenAI Engineer at Sample AI Labs (Remote (India)) — 47.5/100, check eligibility flags; missing: vector databases, fastapi, docker
3. Java Backend Developer at SampleBank IT (Pune) — 13.8/100, check eligibility flags; missing: java, spring boot, kafka

--- Draft for the top match (not submitted) ---
...
Approved by human. Draft saved as application #1 with status 'ready_to_apply'. Nothing was submitted — apply yourself on the employer's site.

Agent memory now holds 3 scored job(s), 1 application(s), preferences: ['preferred_locations', 'remote_ok'].
```

Without `--approve` (and no interactive `y`), the last part instead reads
`Not approved: draft was NOT saved.` and memory holds 0 applications.

### Other CLI commands

```bash
ai-job-agent score --job data/sample_jobs.json          # JSON score output
ai-job-agent remember --key remote_ok --value true      # persist a preference
ai-job-agent recall --query python                      # search agent memory
ai-job-agent applications                               # approved drafts + history
ai-job-agent context --job data/sample_jobs.json --budget 160
```

The context command at a tight 160-token budget ends with:

```text
[estimated tokens: 160/160; included: ['instructions', 'candidate']; truncated: ['job', 'score', 'job_description', 'candidate_detail']]
```

## MCP usage

Start the server (stdio transport):

```bash
ai-job-agent mcp
# or: PYTHONPATH=src python3 -m ai_job_agent mcp
```

Example frames (also in `examples/mcp_requests.jsonl`; pipe that file into
the server to see live responses):

```json
{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "example-client", "version": "0.1"}}}
{"jsonrpc": "2.0", "method": "notifications/initialized"}
{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "remember_preference", "arguments": {"key": "profile", "value": {"name": "Sample Candidate", "skills": ["Python", "React"], "preferred_locations": ["Hyderabad"]}}}}
{"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "score_job", "arguments": {"job": {"title": "Python Developer", "company": "SampleCo", "location": "Hyderabad", "required_skills": ["Python", "Docker"]}}}}
{"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "recall", "arguments": {"query": "python"}}}
```

The `score_job` call returns `structuredContent` including
`"score": 65.0, "matched_skills": ["python"], "missing_skills": ["docker"]`
plus eligibility flags and explanation — and the scored job is written to
agent memory, so a later `recall` finds it.

**Honest scope:** this is a clean subset of MCP, not the full spec. It
implements the stdio transport with `initialize`, `ping`, `tools/list`,
and `tools/call`. It does **not** implement resources, prompts, sampling,
roots, elicitation, or the streamable-HTTP transport, and it does not use
an MCP SDK (there are no dependencies at all).

## Tests, Docker, CI

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v   # 43 tests
docker build -t ai-job-agent . && docker run --rm ai-job-agent
```

GitHub Actions (`.github/workflows/ci.yml`) runs the unit tests on Python
3.11 and 3.12, plus CLI demo and MCP stdio smoke checks.

## Design decisions and trade-offs

- **Deterministic scoring, optional LLM.** A job-fit score a candidate
  acts on should be reproducible and explainable; an LLM's number would
  be neither. The LLM interface exists for explanation/drafting polish,
  fed by the token-budgeted context, and defaults to disabled.
- **Stdlib only.** `sqlite3`, `argparse`, `json`, `unittest`. Zero
  install friction and no supply-chain surface, at the cost of writing
  the MCP framing and skill extraction by hand — which is also the point
  of the exercise.
- **Approximate token counting.** ~4 chars/token is a budgeting heuristic,
  not a model tokenizer. The builder guarantees the *estimate* fits the
  budget; a production version would swap in the target model's tokenizer
  behind the same interface.
- **Skill vocabulary extraction.** Free-text extraction only recognises a
  curated vocabulary (~45 skills with aliases). Explicitly listed
  `required_skills` are always honoured even outside the vocabulary.
  This favours precision over recall — a missed extraction is visible in
  the explanation, a false match would silently inflate a score.
- **Unknowns don't block.** If a posting doesn't state eligible graduation
  years, `graduation_ok` is `null` and the job stays eligible; only a
  known hard-flag failure marks it ineligible.
- **Memory is local-first.** One SQLite file the user owns; no account,
  no cloud sync, no telemetry. The trade-off is no cross-device memory.

## Interview talking points

- Why the approval gate is in the CLI *and* absent as an MCP tool — the
  irreversible action is unreachable by construction, not by prompt.
- How the context builder decides what to drop, and why instructions and
  candidate core outrank the full job description.
- The fingerprint-based upsert that makes re-scoring idempotent.
- Where the MCP subset ends and what adding resources/prompts or the
  streamable-HTTP transport would involve.
- How I'd evaluate scoring quality with labelled profile/job pairs before
  trusting any weight change.

## Roadmap

- Resume PDF/text ingestion into a profile (with human review of the parse)
- Job-posting import from saved HTML/text files (no scraping of sites that
  forbid it, no auto-apply — ever)
- Model-specific tokenizer option for the context builder
- MCP resources for memory snapshots; streamable-HTTP transport
- Score-calibration evaluation set with labelled examples

## Project layout

```text
src/ai_job_agent/
  models.py       profile / job / score dataclasses
  scoring.py      deterministic fit scoring + skill extraction
  memory.py       SQLite agent memory (repository layer)
  context.py      token-budgeted context builder
  drafts.py       shortlist + application draft
  llm.py          optional LLM interface (disabled by default)
  mcp_server.py   MCP stdio JSON-RPC server + tool handlers
  cli.py          argparse CLI with the approval gate
data/             labelled sample profile + sample job postings
examples/         MCP JSON-RPC request frames
tests/            unittest suite (scoring, memory, context, MCP, CLI)
```

## License

MIT © 2026 Edla Ankit. See [LICENSE](LICENSE).
