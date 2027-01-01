---
title: Committed migrations are never edited
when: [pr, hotfix]
block: true
timeout: 2
run: |
  [ -n "$KEEL_BASE_REF" ] || exit 0
  changed=$(git diff --name-only --diff-filter=MD "$KEEL_BASE_REF" -- ':(glob)**/migrations/**')
  if [ -n "$changed" ]; then
    printf '%s\n' "$changed"
    echo "Never modify or delete a committed migration; add a new one instead."
    exit 1
  fi
---

Database migrations that have been merged may already have run somewhere. Changing or
deleting them makes environments diverge; add a new migration instead.
`keel action new migrations-immutable --from migrations-immutable` fills in the migration
directories found in the repository.
