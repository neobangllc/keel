# Action documents

An action is one check. Each lives in its own Markdown file, `.keel/actions/<name>.md`.
The file name is the action's name. keel has no built-in actions, no presets and no
implicit rules: a repository checks exactly what its action files say.

```markdown
---
title: Unit tests
when: [push, pr]
block: true
paths: ["src/**", "tests/**"]
branches: [main, "release/*"]
skip_labels: [skip-tests]
timeout: 15
dir: backend
run: uv run pytest -q
---

Why this check exists, and how to fix a failure. For actions without `run:` this text is
the rule the AI reviewer applies.
```

## Name

The file name without `.md`: letters, digits and `-`, starting with a letter or digit, at
most 64 characters. Names are unique without regard to case (`Lint.md` and `lint.md` clash).
`README.md` in the directory is documentation, not an action.

## Frontmatter

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `title` | string | the name | Shown in output; any language. |
| `when` | list of `push`, `pr`, `hotfix` | `[pr]` | Stages that run the action (see below). |
| `block` | bool | `true` with `run`, `false` without | Whether a failure fails the stage (the PR's `verify` check, the pre-push hook). Non-blocking failures are reported as warnings. |
| `paths` | list of globs | all files | Run only when a changed file matches. |
| `branches` | list of globs | all | Run only when the change targets one of these branches. |
| `skip_labels` | list | none | A pull request with one of these labels skips the action. |
| `timeout` | minutes, 1–360 | `10` | The command is stopped and the action errors after this long. |
| `run` | string | none | Shell command (bash with `-eo pipefail`). Without it the action is an [AI review](ai-review.md). |
| `dir` | relative path | repository root | Working directory for `run`. |
| `ai` | mapping | `ai:` in `.keel/config.yml` | Only for actions without `run`: `provider`, `model`, `api_key_env`, `base_url` for this action ([providers](ai-review.md#providers)). |
| `env` | mapping | none | Plain (non-secret) environment variables for `run`, locally and in CI, e.g. `{CGO_ENABLED: "1"}`. |
| `secrets` | list | none | Names of GitHub secrets the CI job passes to `run` as environment variables; locally they come from your environment. |
| `setup` | list of `go`, `node`, `python` | guessed from `run` | Toolchains the generated CI job prepares before running the command, pinned by SHA and cached: `go` → `actions/setup-go` with `go-version-file` and the module cache, `node` → `actions/setup-node` (plus pnpm when `pnpm-lock.yaml` exists) with the package cache, `python` → `actions/setup-python`. `setup: []` turns the guess off. |

Unknown fields are errors (with a "did you mean" hint), so typos never silently disable a
check.

Globs: `*` matches within one path segment, `**` across segments, `?` one character. A
pattern without wildcards also matches everything below it (`src/api` covers
`src/api/x.py`). Patterns are anchored at the repository root: write `**/*.py`, not `*.py`.

## Stages

| Stage | Where it runs | Which actions |
| --- | --- | --- |
| `push` | the local `pre-push` hook, and pushes to the target branches in CI | `when` contains `push` |
| `pr` | pull requests into the target branches | `when` contains `pr` |
| `hotfix` | pull requests from branches starting with `hotfix/` (configurable) | `when` contains `hotfix` — nothing else |

Each action lists every stage it should run in; a stage never runs an action implicitly.
When a hotfix pull request merges, keel opens an issue listing the `pr` actions the hotfix
skipped ([details](github.md#hotfixes)).

## What `run` commands get

| Variable | Value |
| --- | --- |
| `KEEL_STAGE` | `push`, `pr` or `hotfix` |
| `KEEL_BASE_REF` | commit SHA the change is compared with (empty when unknown) |
| `KEEL_BRANCH` | the branch being checked |
| `KEEL_TARGET_BRANCH` | the branch it goes into |
| `KEEL_CHANGED_FILES` | changed files, one per line (deleted files excluded) |
| `KEEL_CHANGED_FILES_PATH` | a file with the same list, one per line |
| `KEEL_LABELS` | pull request labels, one per line |
| `KEEL_FINDINGS_FILE` | where the command may write [findings](findings.md) |
| `KEEL_ACTION` | the action's name |

Incremental checks use them directly, for example:

```yaml
run: |
  files=$(grep -E '\.py$' "$KEEL_CHANGED_FILES_PATH" || true)
  [ -z "$files" ] || uvx ruff check $files
```

Locally, uncommitted and untracked files count as changed. In CI the change is the
commits between the base and `HEAD`.

## Result

- Exit code 0 passes, anything else fails.
- If the command wrote `KEEL_FINDINGS_FILE`, the findings decide instead (exit codes 0 and 1
  are both accepted): findings not recorded in the baseline fail the action. See
  [findings and baseline](findings.md).
- A command that runs longer than `timeout` errors.

## Commands

```bash
keel action new unit-tests --run "uv run pytest -q" --when push --when pr
keel action new impl-review --title "实现方式审查"      # AI review action
keel action list | show NAME | edit NAME | rm NAME | rename OLD NEW
keel check --action unit-tests
keel sync                                                 # after adding or changing actions
```

Examples to copy: [docs/examples/actions](examples/actions/).
