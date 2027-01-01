---
title: Lint changed Python files
when: [push, pr]
block: true
paths: ["**/*.py"]
timeout: 5
run: |
  files=$(grep -E '\.py$' "$KEEL_CHANGED_FILES_PATH" || true)
  [ -n "$files" ] || exit 0
  echo "$files" | xargs uvx ruff check
  echo "$files" | xargs uvx ruff format --check
---

Only the Python files changed by this push or pull request are linted, so a legacy code
base can adopt ruff gradually. `KEEL_CHANGED_FILES_PATH` lists the changed files.
