---
title: Changelog updated
when: [pr]
block: false
timeout: 2
skip_labels: [no-changelog]
run: |
  [ -n "$KEEL_BASE_REF" ] || exit 0
  code=$(git diff --name-only "$KEEL_BASE_REF" -- src action.yml install.sh)
  [ -n "$code" ] || exit 0
  if ! git diff --name-only "$KEEL_BASE_REF" -- CHANGELOG.md | grep -q .; then
    echo "user-facing code changed but CHANGELOG.md did not:"
    echo "$code"
    exit 1
  fi
---

Changes to `src/`, `action.yml` or `install.sh` add an entry under *Unreleased* in
`CHANGELOG.md` (Keep a Changelog). Add the `no-changelog` label for internal changes.
