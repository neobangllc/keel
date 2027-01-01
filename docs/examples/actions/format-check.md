---
title: Formatting
when: [push, pr]
block: true
timeout: 5
run: make format-check
---

Code is formatted with the project's formatter. Fix locally with the formatter itself
(`gofmt -w .`, `npm run format`, `ruff format`, ...) before pushing.
