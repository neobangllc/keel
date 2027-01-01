---
title: Architecture boundaries
when: [pr]
block: true
run: keel arch-check
---

Imports follow the modules and dependency rules in `docs/architecture.md` (the
`keel:modules` block). Go, TypeScript/JavaScript and Python are checked; Python relative
imports are resolved.

If the rule is wrong, change `docs/architecture.md` in the same pull request (and write an
RFC for a real design change) instead of working around it.
