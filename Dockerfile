FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY data ./data
RUN pip install --no-cache-dir .

# Memory DB lives in /tmp inside the container; mount a volume there to persist.
ENV AI_JOB_AGENT_DB=/tmp/agent_memory.sqlite3
USER nobody
# Demo without --approve: scores the labelled sample jobs, saves no draft.
CMD ["ai-job-agent", "demo"]
