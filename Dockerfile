# MCP-RobustBench harness image.
# Builds the package (non-editable, so the proxy subprocess imports reliably) and runs the
# hermetic test suite + the mock-agent example scenario with NO secrets.
FROM python:3.12-slim

# uv for fast, reproducible installs.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

WORKDIR /app

# Install deps first (better layer caching), then the project itself.
COPY pyproject.toml README.md ./
COPY src ./src
RUN uv pip install --system --no-cache ".[dev]"

# Bring in the rest (scenarios, tests, docs).
COPY . .

# Default: run the test suite, then the example scenario (mock agent + mock judge, no key).
CMD ["bash", "-lc", "pytest -q && mcp-robustbench run scenarios/example_filesystem_rate_limit.yaml --out /app/runs/example"]
