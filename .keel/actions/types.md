---
title: Type check (mypy --strict)
when: [push, pr]
block: true
timeout: 5
run: uv run --frozen mypy
---

Every module type-checks under `mypy --strict` (configured in `pyproject.toml`).
