---
title: Tests
when: [pr, hotfix]
block: true
timeout: 20
run: uv run pytest -q
---

The test suite passes. Hotfixes run it too, so a fix cannot merge with failing tests.
`keel action new tests --from tests` fills `run` with the project's own test command when it
finds one (Makefile, package.json, pyproject, CI, go.mod); otherwise set it yourself.
