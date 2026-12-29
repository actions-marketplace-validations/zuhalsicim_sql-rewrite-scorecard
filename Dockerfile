# Copyright 2026 Zuhal Karadavut
# SPDX-License-Identifier: Apache-2.0

FROM python:3.12-slim

LABEL org.opencontainers.image.title="sql-rewrite-scorecard" \
      org.opencontainers.image.description="Lean 4-verified SQL three-valued logic schema gate and SARIF 2.1.0 linter" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/zuhalsicim/sql-rewrite-scorecard" \
      org.opencontainers.image.url="https://zuhalsicimkaradavut.com/sql-rewrite-scorecard/"

WORKDIR /app
COPY pyproject.toml README.md LICENSE NOTICE schema_gate.py optimizer_audit.py ./
COPY src ./src

RUN pip install --no-cache-dir --no-deps . \
    && useradd --create-home --uid 10001 appuser

USER appuser
WORKDIR /workspace

ENTRYPOINT ["sql-rewrite-gate"]
CMD ["--help"]
