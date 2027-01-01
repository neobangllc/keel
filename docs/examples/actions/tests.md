---
title: Tests
when: [pr, hotfix]
block: true
timeout: 20
run: uv run pytest -q
---

The test suite passes. Hotfixes run it too, so a fix cannot merge with failing tests.
A failing test is fixed or, if the behaviour changed on purpose, updated in the same change.
