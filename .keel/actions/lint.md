---
title: Lint and format
when: [push, pr, hotfix]
block: true
timeout: 5
run: |
  uv run --frozen ruff check
  uv run --frozen ruff format --check
---

Code passes `ruff check` and is formatted with `ruff format`. Fix with
`uv run ruff check --fix && uv run ruff format`.
