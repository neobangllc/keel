# GitHub integration

`keel sync` turns `.keel/actions/` and `.keel/config.yml` into GitHub configuration.
Everything it writes is generated: change the source files and run `keel sync` again.

## The workflow: `.github/workflows/keel.yml`

- Triggers: pull requests into `branches` and pushes to `branches`.
- **One job per action.** The job runs only in the stages the action lists: pull requests
  (`pr`), pull requests from `hotfix/` branches (`hotfix`), pushes (`push`). Inside the job
  keel applies `paths`, `branches` and `skip_labels` and prints why it skipped.
- **One gate: `verify`.** It fails when any blocking action failed or was cancelled. Make
  `verify` the required status check; adding or removing actions never changes the
  ruleset.
- `permissions: contents: read` for every job; only `hotfix-followup` gets `issues: write`.
- AI actions receive the secret named by `ai.api_key_env` (default `ANTHROPIC_API_KEY`).
  Add it under Settings → Secrets and variables → Actions. Without it they report
  "skipped".

### Pinning

Every `uses:` is pinned to a full commit SHA:

```yaml
- uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
- uses: neobangllc/keel@<40-character sha> # v4.0.0
```

`keel.pin: tag` uses `@v4.0.0` instead. `keel update [VERSION]` moves the pin to another
release and re-resolves the SHA. The keel Action installs keel and its dependencies from the
`uv.lock` of that exact commit.

## Toolchains and caching

Each action's job prepares the toolchain its command needs before keel runs it, pinned by
SHA and cached: `go …` → `actions/setup-go` with `go-version-file` and the module cache,
`npm`/`pnpm`/`npx`/`node` → `actions/setup-node` (and pnpm) with the package cache. Without
a cache, a `go vet ./...` that takes seconds locally spent minutes downloading modules in CI.
Set `setup:` in the action to choose explicitly, `env:` for plain variables and `secrets:`
for GitHub secrets the command needs.

## A repository that already has CI

Keep the existing workflows. keel jobs run one command on a plain runner; tests that need
services (a database, a queue) stay in your CI. Make the ruleset require those jobs too:

```yaml
# .keel/config.yml
merge:
  required_checks: [test, docker]
```

## The pre-push hook

When at least one action has `when: push`, `keel sync` installs `.git/hooks/pre-push`
(respecting `core.hooksPath`), which runs `keel check --stage push`. If another tool
(lefthook, husky, pre-commit) already owns the hook, keel leaves it alone and tells you to
call `keel check --stage push` from it. Skip once with `git push --no-verify`.

In a linked `git worktree` the hooks directory is shared by every worktree of the
repository, so `keel sync` does not install the hook there unless you pass `--hook`.
`--no-hook` never touches hooks.

## Rulesets and merge settings

`keel sync` writes `.keel/ruleset.json` so the branch policy is reviewed like code.
`keel sync --github` applies it:

- a ruleset named `keel` on every branch in `branches`: no deletion, no force push, pull
  requests with `merge.required_approvals`, `merge.methods` as allowed merge methods, the
  `verify` check (reported by GitHub Actions only) plus `merge.required_checks`, and linear
  history when `merge.linear_history` is set;
- repository settings: the same merge methods, delete branches after merge.

Several protected branches (for example `dev` and `main`) and merge commits are supported:

```yaml
branches: [dev, main]
merge:
  methods: [merge, squash]
```

### When rulesets cannot be applied

keel does not fail; it prints what is missing:

- **Permission**: the token needs admin rights on the repository. With the GitHub CLI run
  `gh auth login` (scope `repo`); a fine-grained token needs *Administration: Read and
  write*. `GITHUB_TOKEN` in Actions cannot change rulesets.
- **Plan**: rulesets on private repositories need GitHub Pro, Team or Enterprise.
- **Manual fallback**: a repository admin imports `.keel/ruleset.json` under Settings →
  Rules → Rulesets → New ruleset → Import a ruleset.

`--strict` turns this into exit code 1, for automation.

## Hotfixes

Branches starting with `hotfix_prefix` (default `hotfix/`) are hotfixes. Their pull
requests run only the actions whose `when` includes `hotfix`, usually a fast subset (lint,
smoke tests). When such a pull request is merged, the `hotfix-followup` job opens an issue:

- a checklist of the actions a normal pull request runs that the hotfix skipped, and the
  command to run them against the hotfix (`keel check --stage pr --base <sha>`);
- reminders to write an RFC or update `docs/architecture.md` if needed, and to add a
  regression test.

The issue is opened once per pull request.
