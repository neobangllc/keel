---
title: Type check
when: [pr]
block: true
timeout: 10
run: npx tsc --noEmit
---

The code type-checks. Fix the reported type errors; do not silence them with casts or
ignore comments unless the checker is provably wrong, and then say why.
