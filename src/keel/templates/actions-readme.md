# keel actions

Each `*.md` file in this directory is one check; the file name is its name.

```markdown
---
title: Unit tests            # any language
when: [push, pr]             # push (pre-push hook), pr, hotfix
block: true                  # fail the PR? default: true with run, false without
paths: ["src/**"]            # only when these files change (optional)
branches: [main]             # only for PRs into these branches (optional)
skip_labels: [skip-tests]    # a PR with this label skips the check (optional)
timeout: 10                  # minutes
run: pytest -q               # without run, an AI reviews the diff against this file
---

Why the check exists and how to fix a failure.
```

Commands get `KEEL_STAGE`, `KEEL_BASE_REF`, `KEEL_CHANGED_FILES` (newline separated),
`KEEL_CHANGED_FILES_PATH`, `KEEL_TARGET_BRANCH`, `KEEL_LABELS` and `KEEL_FINDINGS_FILE`.

`keel action new <name>` creates one; `keel check` runs them; `keel sync` regenerates
the GitHub workflow and the pre-push hook. Examples:
https://github.com/neobangllc/keel/tree/main/docs/examples/actions
