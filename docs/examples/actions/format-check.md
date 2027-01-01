---
title: Formatting
when: [push, pr]
block: true
timeout: 5
run: make format-check
---

Code is formatted exactly as the project's formatter writes it, so diffs show only real
changes. Fix a failure by running the formatter on the reported files and committing the
result.
