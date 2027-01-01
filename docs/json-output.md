# JSON output and exit codes

Every onboarding command accepts `--json` and then prints one JSON document on stdout
(progress and command output go to stderr). Fields are only ever added in minor releases,
never renamed or removed (see [versioning](versioning.md)).

Common exit codes: `0` success, `1` "not yet" (a step is incomplete or a check failed),
`2` a usage or configuration error (message on stderr).

## `keel setup status --json`

Exit `0` when every required step is done, `1` when steps remain (not an error), `2` for a
configuration error.

```json
{
  "complete": false,
  "next": {"step": "actions", "do": "run `keel action suggest`, ask the user which to add, then ..."},
  "steps": [
    {"id": "init", "title": "Initialize keel", "done": true, "required": true,
     "detail": "config, architecture doc, RFC template and AGENTS.md block exist", "next": ""}
  ],
  "remote": {"checked": false, "error": null}
}
```

Step ids, in order: `init`, `architecture`, `actions`, `baseline`, `sync` (required),
`ai-keys`, `rulesets` (optional). `next` is the first required step that is not done, else
the first optional one, else `null`. With `--remote`, `ai-keys` also reports whether each
GitHub secret exists (names only; values are never read) and `rulesets` whether keel's
ruleset is applied; `remote.error` explains a failed GitHub check.

## `keel inspect --json`

Exit `0`.

| Field | Content |
| --- | --- |
| `root`, `files` | repository path, number of files considered |
| `languages` | `[{name, files, bytes, percent}]`, by size |
| `build_files` | `[{path, kind}]` (`go`, `node`, `python`, `typescript`, `make`, …) |
| `commands` | `[{kind, command, source, note?}]`; `kind` is `test`, `lint`, `format`, `typecheck`, `build` or `other`; project commands first, then CI steps, then defaults inferred from `go.mod`; `note` mentions environment variables the CI job sets |
| `tool_configs` | `[{tool, path}]` (golangci-lint, eslint, prettier, ruff, mypy, semgrep, …) |
| `ci` | `[{path, system, jobs, run, env, generated_by_keel}]`; `run` holds the first line of each step, `env` the names of job-level variables |
| `dockerfiles` | paths (BuildKit `*.dockerignore` files excluded) |
| `sql` | `{files, directories: [{path, files}], migration_dirs}` |
| `tree` | `[{path, files}]` down to `--depth` |
| `modules` | candidate modules: `[{name, paths, files, language, imports, imported_by}]` |
| `dependencies` | `[{from, to, imports, test_imports}]` between candidate modules |
| `tools` | `{name: installed}` for go, node, npm, pnpm, python3, uv, ruff, docker, semgrep, … |
| `keel` | `{initialized, actions, actions_error, conventional_commits, declared_modules}` |

## `keel arch modules --json [--draft] [--group ...]`

Exit `0`. `{candidates, dependencies}` as in `inspect` (`modules`/`dependencies`); every
dependency has `imports` (production code) and `test_imports`; modules have `imports` and
`test_imports`. When `docs/architecture.md` declares modules,
`declared: {modules, dependencies, violations}`; with `--draft`, `draft_block`: a complete
`keel:modules` block allowing today's production imports, with test files excluded.

With `--group`: `{groups, dependencies, violations: [{rule, count, examples}], unassigned:
[{path, files}], draft_block}`.

## `keel action catalog --json`

Exit `0`. `[{name, title, kind, summary}]`; `kind` is `command` or `ai`.

## `keel action suggest --json`

Exit `0`. Recommended first:

```json
[{"name": "tests", "title": "Tests", "kind": "command", "priority": "recommended",
  "reason": "the project already has a test command (.github/workflows/ci.yml: CI step)",
  "run": "go test -race ./...", "tools": [{"name": "go", "installed": true}],
  "exists": false, "create": "keel action new tests --from tests"}]
```

`run` is `null` when the catalog document's own command is used. Nothing is installed or
created.

## `keel action new NAME [--from ENTRY] --json`

Exit `0`; `2` when the name exists or the entry is unknown.
`{"created": ".keel/actions/tests.md", "name": "tests", "run": "go test ./...", "kind": "command"}`

## `keel action set NAME ... --json`

Exit `0`; `2` when the result would be invalid. `{updated, when, block, paths, run, setup}`.

## `keel action list --json`

Exit `0`. `[{name, title, kind, when, block, run, paths, path}]`.

## `keel baseline init --json [--action NAME]`

Exit `0` when every command action could be recorded, `1` when some fail today without
reporting findings (they are listed under `cannot_baseline`), `2` when a baseline already
exists (or the action already has entries).

```json
{"recorded": {"sql-safety": 12}, "clean": ["tests"],
 "cannot_baseline": {"lint": "command exited with 127 (command not found: ...)"},
 "skipped": {"implementation-review": "AI review findings are not baselined"}}
```

## `keel guide agent --json` / `keel guide skill --json`

Exit `0`. `{"markdown": "..."}`; for `skill`, `{"path": ".claude/skills/keel/SKILL.md",
"markdown": ...}`, with `--install` `{"path", "action"}` where `action` is `create` or `skip`.

## Other commands

`keel check --json` is described in the [CLI reference](cli.md#keel-check);
`keel arch-check --json` and `keel scan` print the [findings protocol](findings.md).
