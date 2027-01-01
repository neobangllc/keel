# CLI reference

```text
keel <command> [options]
```

Exit codes: `0` success, `1` a blocking check failed (or `--strict` was not satisfied),
`2` a usage or configuration error, `130` interrupted.

The commands in the order you use them. Set up once: `guide agent` → `setup status` →
`init` → `inspect` → `arch modules` → `action suggest` / `action new --from` →
`baseline init` → `sync`. Afterwards CI and the pre-push hook run `check`. To change checks:
`action ...`, `baseline ...`, `sync`. Every onboarding command has `--json`; schemas and exit
codes: [JSON output](json-output.md).

| Command | Purpose |
| --- | --- |
| [`guide`](#keel-guide) | the setup playbook for coding agents; a Claude Code skill |
| [`setup status`](#keel-setup-status) | the onboarding checklist and the single next step |
| [`inspect`](#keel-inspect) | read-only facts about the repository |
| [`arch modules`](#keel-arch-modules) | candidate modules and today's imports, a draft `keel:modules` block |
| [`init`](#keel-init) | create the architecture doc, RFC template, `.keel/` and assistant guidance |
| [`check`](#keel-check) | run the actions for a stage |
| [`sync`](#keel-sync) | generate the workflow, pre-push hook and ruleset |
| [`action`](#keel-action) | create and manage action documents |
| [`rfc`](#keel-rfc) | create and manage RFCs |
| [`ai test`](#keel-ai-test) | check the AI provider, key, endpoint and model |
| [`arch-check`](#keel-arch-check) | deterministic architecture check |
| [`scan`](#keel-scan) | regex check that emits findings |
| [`baseline`](#keel-baseline) | record or prune accepted findings |
| [`update`](#keel-update) | pin a keel release and re-sync |
| [`migrate`](#keel-migrate) | convert a keel v3 `keel.yml` |
| [`hotfix-report`](#keel-hotfix-report) | (CI) open the hotfix follow-up issue |
| `version` | print the version (`keel --version` too) |

## keel guide

```text
keel guide agent [--json]
keel guide skill [--install] [--json]
```

`agent` prints the Markdown playbook coding agents follow to set up and maintain keel:
order, commands, where to ask the user, and stop points (work on a branch and open a pull
request, no `keel sync --github` without consent, never read key values). `skill` prints a
Claude Code skill pointing to it; `--install` writes `.claude/skills/keel/SKILL.md` (never
overwrites).

## keel setup status

```text
keel setup status [--json] [--remote] [--repo OWNER/NAME]
```

Shows each onboarding step (initialized, design written and `keel:modules` valid, actions
present and valid, baseline recorded, generated files up to date, AI keys set, rulesets
applied) and exactly one next step with the command to run or the file to edit. Local and
read-only; `--remote` also asks the GitHub API for secret names and rulesets. Exit codes:
0 = every required step is done, 1 = steps remain (not an error), 2 = configuration error.

## keel inspect

```text
keel inspect [--json] [--depth N]
```

Read-only facts, no network and no AI: languages and their share, build files, the
project's own test/lint/format/type-check commands (Makefile targets, package.json scripts,
pyproject tools, CI steps, go.mod), tool configs, CI, Dockerfiles, SQL and migration
directories, a directory tree (`--depth`, default 2), candidate modules with the imports
between them, installed tools and keel's own state.

## keel arch modules

```text
keel arch modules [--json] [--draft] [--group NAME=PATH[,PATH...]]...
```

Candidate modules (children of `internal/`, `pkg/`, `cmd/`, `src/`, …, or top-level
directories) and today's imports between them, using the same import resolution as
`keel arch-check`. If `docs/architecture.md` declares modules, also their dependencies and
the number of violations. `--draft` adds a `keel:modules` block that allows exactly today's
production imports; test files are excluded and their imports listed separately.
`--group` (repeatable, outermost layer first) recomputes everything for those layers:
layer-to-layer imports, violations with examples, directories in no layer, and a block for
the layers ([details](architecture-check.md#from-directories-to-layers)).

## keel init

```text
keel init [--dry-run] [--offline]
```

Creates `.keel/config.yml`, `docs/architecture.md`, `docs/rfc/0000-template.md`,
`.keel/actions/README.md`, and a marked block (`<!-- keel:start -->` … `<!-- keel:end -->`)
in `AGENTS.md` and `CLAUDE.md`. Existing files are skipped; in `AGENTS.md` / `CLAUDE.md` only
the marked block is inserted or refreshed. Reruns change nothing. If writing fails, every
file and directory created so far is removed again.

- `--dry-run` prints the plan without writing.
- `--offline` skips looking up the commit SHA of the keel release (run `keel update` later).

## keel check

```text
keel check [--stage push|pr|hotfix] [--action NAME] [--target BRANCH] [--base REF]
           [--label LABEL]... [--all-files] [-v | --verbose] [--json]
```

Runs the actions whose `when` includes the stage, skipping those filtered out by
`paths`, `branches` or `skip_labels`.

- `--stage`: default `pr`, or `hotfix` on a branch starting with `hotfix_prefix`. In GitHub
  Actions the stage comes from the event (push → `push`; pull request → `pr` or `hotfix`).
- `--action NAME`: run only this action.
- `--target BRANCH`: target branch (default: the first of `branches`; in CI the PR base).
- `--base REF`: compare with this commit (default: merge base with the target; for
  `--stage push`, the upstream of the current branch).
- `--label LABEL`: act as if the pull request had this label (repeatable).
- `--all-files`: treat every tracked file as changed, to see what each check finds in the
  existing code (useful while setting up; findings already in the baseline still pass).
- `-v`, `--verbose`: stream every command's output. By default output is shown only for
  commands that fail without reporting findings; baselined findings appear as a count.
- `--json`: print machine-readable results, including each command's captured `output`.

In GitHub Actions failures are also written as annotations and to the job summary.

## keel sync

```text
keel sync [--dry-run] [--github] [--repo OWNER/NAME] [--strict] [--hook | --no-hook]
```

Writes `.github/workflows/keel.yml`, `.keel/ruleset.json`, installs or removes the local
`pre-push` hook (only when an action has `when: push`; hooks not written by keel are never
touched), and applies `format_hook`. See [GitHub integration](github.md).

- `--dry-run`: print a diff of what would change.
- `--github`: also apply merge settings and the ruleset through the GitHub API (token from
  `GH_TOKEN`, `GITHUB_TOKEN` or `gh auth token`). Missing permissions or plans without
  rulesets produce an explanation instead of an error.
- `--repo`: the repository (default: from the `origin` remote).
- `--strict`: exit 1 when GitHub settings could not be applied.
- `--hook`: install the pre-push hook even in a linked `git worktree`. By default `sync`
  skips the hook there, because the hooks directory is shared by every worktree.
- `--no-hook`: never install, update or remove the pre-push hook.

`sync` warns when a generated file or an action is ignored by `.gitignore`.

## keel action

```text
keel action list [--json]
keel action catalog [--json]
keel action suggest [--json]
keel action new NAME [--from ENTRY] [--run CMD] [--title TITLE] [--when push|pr|hotfix]... [--block | --no-block] [--json]
keel action show NAME
keel action edit NAME          # $VISUAL / $EDITOR, validated after saving
keel action rm NAME            # also drops its baseline entries
keel action rename OLD NEW     # also moves its baseline entries
keel action set NAME [--title T] [--when push,pr] [--block | --no-block] [--paths GLOBS]
                [--branches B] [--skip-labels L] [--timeout MIN] [--run CMD] [--dir DIR]
                [--setup go,node] [--env NAME=VALUE]... [--unset FIELD]... [--json]
```

`catalog` lists the ready-made actions shipped with keel ([docs/examples/actions](examples/actions/)).
`suggest` recommends the ones that fit this repository, explains why, fills in the commands
the repository already uses and says which tools are missing; it installs and creates
nothing. `new --from ENTRY` starts from a catalog entry with those commands filled in
(`--run` overrides). Without `--from` and `--run`, `new` creates an AI review action. Run
`keel sync` afterwards.

## keel rfc

```text
keel rfc new 'TITLE'
keel rfc list
keel rfc show N
keel rfc status N draft|accepted|superseded [--by M]
```

`new` copies `docs/rfc/0000-template.md` (or the built-in template) to
`docs/rfc/NNNN-<slug>.md` with `status: draft`. Accepted RFCs are context for people, AI
assistants and AI review actions; drafts are not.

## keel ai test

```text
keel ai test [--action NAME]
```

Sends one tiny request with the provider settings from `.keel/config.yml` (or, with
`--action`, from that AI action's `ai:` override) and prints the provider, endpoint, model,
whether the key variable is set, and the tokens used. Exit 0 when the request works, 1 when
it does not (missing key, wrong endpoint or model, unexpected answer), 2 for configuration
errors. See [AI review](ai-review.md#providers).

## keel arch-check

```text
keel arch-check [--doc PATH] [--changed-only] [--json]
```

Checks imports of Go, TypeScript/JavaScript and Python files against the `keel:modules`
block of `docs/architecture.md` ([format](architecture-check.md)). Writes findings to
`KEEL_FINDINGS_FILE` when set, so it works with the baseline. Exit 1 when there are
findings. `--changed-only` reports only files listed in `KEEL_CHANGED_FILES`.

## keel scan

```text
keel scan --rule ID --pattern REGEX [--message TEXT] [--include GLOB]... [--exclude GLOB]...
          [--multiline] [--ignore-case] [--changed-only]
```

Reports every match of a Python regular expression in tracked text files as a finding
(written to `KEEL_FINDINGS_FILE` when set). `--multiline` matches across lines.
A line containing `keel:allow ID` (or `keel:allow all`) is accepted.

## keel baseline

```text
keel baseline init   [--action NAME] [--json]
keel baseline update [--action NAME] [--stage STAGE] [--allow-growth --reason TEXT]
keel baseline prune  [--action NAME] [--stage STAGE]
```

`init` is for the first time: it runs every command action once over all files (stages and
path filters are ignored) and records today's findings. It refuses when a baseline exists;
`--action` records a new action that has no entries yet. Actions that fail without
reporting findings cannot be baselined and are listed (exit 1). `update` records current
findings; adding entries to an action that already has some needs `--allow-growth` and a
`--reason`, which is saved in the file. `prune` removes entries whose findings are gone.
See [findings and baseline](findings.md).

## keel update

```text
keel update [VERSION]
```

Sets `keel.version` and `keel.sha` in `.keel/config.yml` to a release (default: the latest
stable one), resolving the tag to its commit, then runs `keel sync`. In a keel v3
repository it asks you to run `keel migrate` first.

## keel migrate

```text
keel migrate [--dry-run] [--prune]
```

Converts a keel v3 `keel.yml` into `.keel/config.yml`, action documents and the
`keel:modules` block, and prints what was converted and what needs manual work. `--prune`
also deletes keel v3 files (`keel.yml`, `.keel/bin/keel`, `.keel/answers.yml`, …). See the
[migration guide](migration.md).

## keel hotfix-report

Used by the generated `hotfix-followup` job after a hotfix pull request merges: opens (once)
an issue listing the actions the hotfix skipped. Needs `GH_TOKEN` with `issues: write`.
