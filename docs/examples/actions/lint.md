---
title: Lint
when: [push, pr]
block: true
timeout: 10
run: make lint
---

The linter reports no problems in the code. Fix each reported problem; if a report is
wrong, silence it with the linter's own mechanism and say why in a comment.
