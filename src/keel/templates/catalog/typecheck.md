---
title: Type check
when: [pr]
block: true
timeout: 10
run: npx tsc --noEmit
---

The code type-checks. `keel action new typecheck --from typecheck` uses the project's own
type-check command when it has one (`npm run typecheck`, `mypy`, ...).
