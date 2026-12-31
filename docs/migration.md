# Migration guides

## keel 4.0 → 4.1

Nothing to change: a 4.0 `.keel/config.yml` works as before (Anthropic,
`claude-sonnet-5-5`, `ANTHROPIC_API_KEY`). To use another provider, set `ai.provider` and
`ai.model` (and the matching secret), see [AI review → Providers](ai-review.md#providers),
run `keel sync`, and check the setup with `keel ai test`. When installing keel yourself
with an OpenAI-format provider, add the extra: `uv tool install 'keel-review[ai,openai]'`.
One behaviour change: AI answers are validated strictly; malformed findings now make the
action error instead of being dropped silently.

# Migrating from keel 3 to keel 4

keel 4 replaces `keel.yml`, presets and implicit rules with documents: `.keel/config.yml`
for a few repository settings, one `.keel/actions/<name>.md` per check,
`docs/architecture.md` and `docs/rfc/`. The `v3` branch is unchanged; keel 3.x gets
security fixes until 2027-06-30. Older guides (1.x → 2.x, 2.x → 3.x) are in the
[v3 branch](https://github.com/neobangllc/keel/blob/v3/docs/migration.md).

## Steps

```bash
uv tool install keel-review           # or: curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | sh
git switch -c chore/keel-v4
keel migrate --dry-run                # read the report
keel migrate                          # writes config, actions, docs; never overwrites files
keel check                            # run the converted actions locally
keel baseline update                  # only if you relied on v3 baselines (see below)
keel update                           # pin the keel release by commit SHA
keel sync                             # regenerate .github/workflows/keel.yml and the hook
keel migrate --prune                  # optional: delete keel.yml and other v3 files
git add -A && git commit -m "chore: migrate to keel v4"
```

Then make `verify` the required check (`keel sync --github`, or import
`.keel/ruleset.json`), and add `ANTHROPIC_API_KEY` as a secret if you add AI actions.

## What `keel migrate` converts

| keel 3 | keel 4 |
| --- | --- |
| `github.branch` | `branches: [<branch>]` in `.keel/config.yml` (add more branches there) |
| presets `go-backend`, `node-web`, `python-service`, `observability` | their rules, as actions (below) |
| rule `type: pattern` / `regex` | action running `keel scan --rule … --pattern …` |
| rule `type: path-immutable` | action with a `git diff --diff-filter=MD` script |
| rule `type: co-change` | action with a `git diff` script |
| rule `type: root-guard` | action listing unexpected top-level entries |
| `rules.<id>.enabled: false` | not migrated |
| `actions.<name>.run` | action with the same `run`, `dir`, `paths`, `timeout`; `required` → `block` |
| `languages.go/node/python` (`ci` component) | one action per project with the v3 commands (gofmt, vet, test; install + scripts; ruff + tests) |
| `architecture.modules`, `architecture.forbid` | the `keel:modules` block in `docs/architecture.md`, plus an action running `keel arch-check` |
| `commit-lint` | `pr-title` action (Conventional Commits) |
| `pr-contract`, `strict-pr`, `github.require_issue` | `pr-description` action |

## What it does not convert (the report lists each one)

| keel 3 | Instead |
| --- | --- |
| implicit SQL, logging and flaky-test rules (added when no language preset was listed) | keel 4 has no implicit rules; copy what you want from [the examples](examples/actions/) |
| `docker-service` (`dockerfile` rules) | [hadolint](examples/actions/hadolint.md) (DL3002 checks the user) or an AI action |
| `actions.<name>.uses` | GitHub Actions cannot run locally; use `run:` or keep them in your own workflow |
| `secrets` (gitleaks) | [gitleaks example](examples/actions/gitleaks.md) |
| `.keel/baselines.txt` | fingerprints changed; run `keel baseline update` after migrating |
| `ci_mode`, `ci_caller_job`, `aggregate_gate`, `skip_draft`, `codeowners`, `commit_scopes` | the generated workflow always has one `verify` gate |
| components `hooks`, `pr-template`, `issue-templates`, `codeowners`, `dependabot`, `security-policy`, `editorconfig`, `gitignore`, `ai`, `docs`, `release` | the files stay in your repository; keel no longer generates or updates them |
| presets `feishu-alerts`, `slack-alerts`, `production-service` | removed in 3.0 (keel-stack) |

## Behaviour changes to know

- **No implicit checks.** An empty `.keel/actions/` checks nothing.
- **Branches and merge methods are yours**: `branches: [dev, main]`, `merge.methods:
  [merge]` are fine; linear history is opt-in.
- **Pinned by SHA.** Generated workflows no longer use `@v3`; `keel update` moves the pin.
- **`keel init` never overwrites** `AGENTS.md`, `CLAUDE.md`, `.claude/settings.json` or any
  other file; it adds a marked block to `AGENTS.md`/`CLAUDE.md` only.
- **The formatting hook is off** by default (`format_hook` in `.keel/config.yml`).
- **Secret scanning settings** are no longer changed by `keel sync --github`; enable secret
  scanning and push protection yourself under Settings → Code security.
- The CLI is a Python package (`keel-review`); `.keel/bin/keel` is no longer used.
