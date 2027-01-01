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

Python files changed by a push or pull request pass `ruff check` and `ruff format
--check`. Only the changed files are checked, so existing code adopts the rules as it is
touched.
