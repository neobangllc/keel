---
title: Lint
when: [push, pr]
block: true
timeout: 10
run: make lint
---

The project's linter passes. `keel action new lint --from lint` fills `run` with the lint
command found in the repository (`go vet ./...`, `npm run lint`, `ruff check`, ...).
