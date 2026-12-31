---
title: SQL is parameterized
when: [pr]
block: true
paths: ["**/*.py", "**/*.go", "**/*.ts", "**/*.js"]
run: >-
  keel scan --rule sql-format --multiline
  --pattern '(?i)(execute|query|raw)\(\s*(f["\x27]|["\x27][^"\x27]*\b(select|insert|update|delete)\b[^"\x27]*["\x27]\s*(%|\+|\.format))'
  --include '**/*.py' --include '**/*.go' --include '**/*.ts' --include '**/*.js'
  --exclude '**/tests/**' --exclude '**/*_test.go'
  --message 'SQL built from strings; pass parameters to the driver instead'
---

Queries pass values as driver parameters (`cursor.execute("... WHERE id = %s", (id,))`,
`db.Query("... WHERE id = $1", id)`), never by formatting strings. `--multiline` catches
calls whose SQL starts on the next line.

Existing violations: record them with `keel baseline update --action sql-safety` and fix
them over time. Accept a reviewed exception with `# keel:allow sql-format` on the line.
