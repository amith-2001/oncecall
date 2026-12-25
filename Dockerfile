# syntax=docker/dockerfile:1
# Three images from one file: `part` runs the bank and the gateway, `agent` adds Claude Code,
# and `tests` adds the tests.

FROM python:3.12-slim-bookworm AS part
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
# This image leaves Python's own library uncompiled, which adds seconds to every restart after a crash.
RUN python -m compileall -q -j 0 /usr/local/lib/python3.12
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY pyproject.toml README.md LICENSE ./
COPY src src
RUN pip install --no-deps . \
 && useradd --create-home --uid 1000 oncecall \
 && install -d -o oncecall /data /claude \
 && chown oncecall /app
USER oncecall
ENTRYPOINT ["python", "-m", "oncecall.part", "--data", "/data"]

FROM part AS tests
USER root
RUN pip install pytest==9.2.0 pytest-xdist==3.9.0
COPY tests tests
USER oncecall
ENTRYPOINT []
CMD ["pytest", "-q"]

# Claude Code is one program. npm only fetches the right one for this computer.
FROM node:22-slim AS claude
ARG CLAUDE_CODE_VERSION=2.1.285
RUN npm install --global --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && cp "$(readlink -f "$(command -v claude)")" /claude

FROM part AS agent
COPY --from=claude /claude /usr/local/bin/claude
ENV CLAUDE_CONFIG_DIR=/claude DISABLE_AUTOUPDATER=1
