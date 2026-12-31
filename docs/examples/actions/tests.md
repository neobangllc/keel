---
title: Tests
when: [pr, hotfix]
block: true
timeout: 20
run: uv run pytest -q
---

The test suite passes. Replace `run` with your project's command (`go test -race ./...`,
`npm test`, `cargo test`). Hotfixes run it too, so a fix cannot merge with failing tests.
