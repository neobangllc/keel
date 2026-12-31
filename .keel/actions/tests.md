---
title: Unit and integration tests
when: [pr, hotfix]
block: true
timeout: 15
run: uv run --frozen pytest -q --cov
---

All tests pass and branch coverage stays at or above 90%. The full Linux/macOS ×
Python 3.11–3.14 matrix runs in `.github/workflows/ci.yml`.
