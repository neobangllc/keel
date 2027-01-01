# Changelog

All notable changes to keel are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/); the public API and the deprecation policy are
described in [docs/versioning.md](docs/versioning.md).

## [Unreleased]

## [4.3.0] — 2027-01-01

Fixes from the first real onboarding (nichepop-backend, done by an agent with
`keel guide agent` only).

### Added

- `keel sync --no-hook` and `--hook`. In a linked `git worktree` (its `.git/hooks` is shared
  by every worktree) `keel sync` no longer installs the pre-push hook unless `--hook` is
  given, and says so.
- `keel check --all-files` shows what each check finds in the existing code; `-v` streams
  every command's output.
- `keel arch modules --group NAME=PATH,...`: group directories into layers and get the
  layer-to-layer imports, violations with examples, unassigned directories and a draft
  block. Imports from test files are counted separately everywhere, and drafts exclude test
  files (recommended patterns for Go, TS/JS and Python are documented).
- Action fields `env` (plain variables), `secrets` (GitHub secret names) and `setup`
  (`go`, `node`, `python`; guessed from the command). Generated jobs prepare the toolchain
  with `actions/setup-go` (`go-version-file`, module cache) and `actions/setup-node`
  (package cache, pnpm), pinned by SHA.
- `keel action set NAME --when … --no-block …` changes an action without an editor.
- `keel init`, `keel sync` and `keel setup status` warn when a generated file is ignored
  by `.gitignore`.
- The agent playbook explains repositories that already have CI (keep it, require its jobs
  with `merge.required_checks`), test files in the architecture, layers, `--all-files`,
  editing actions and the worktree hook rule.

### Changed

- `keel check` shows a command's output only when it fails without reporting findings
  (baselined findings appear as a count); `--json` includes the captured output.
- Catalog actions describe their rule instead of how to use the catalog; titles are all in
  English; "record existing problems" is always `keel baseline init`.
- `keel action suggest` ignores languages below 2% of the code; `sql-safety` created with
  `--from` scans only the languages the repository uses.
- Multi-line commands are written as YAML `|` blocks.
- `keel setup status` explains that exit code 1 means "not finished yet".
- README install examples no longer name a stale version.

## [4.2.0] — 2027-01-01

### Added

- Commands that let a coding agent (or a person) set up keel step by step; each has
  `--json` ([schemas](docs/json-output.md)):
  - `keel guide agent`: the setup playbook for agents (order, commands, when to ask the user,
    stop points); `keel guide skill [--install]`: a Claude Code skill pointing to it.
  - `keel setup status [--remote]`: the onboarding checklist and the single next step.
  - `keel inspect`: read-only repository facts (languages, build files, existing commands
    from Makefiles, package.json, pyproject, CI and go.mod, CI env names, Dockerfiles, SQL and
    migrations, a directory tree, candidate modules and their imports).
  - `keel arch modules [--draft]`: candidate modules, today's imports between them and a
    draft `keel:modules` block.
  - `keel action catalog`, `keel action suggest`, `keel action new NAME --from ENTRY`: the
    example actions ship with keel; suggestions say why they fit, use the repository's own
    commands and report missing tools. New catalog entries: `lint`, `format-check`,
    `typecheck`, `migrations-immutable`.
  - `keel baseline init [--action NAME]`: records existing findings the first time (all
    command actions, all files).
- `keel init` points `AGENTS.md` / `CLAUDE.md` to the playbook and `keel setup status`.
- "Let your coding agent set up keel" guide (English and Chinese); the READMEs are organized
  as set up once / what happens automatically / change the checks.

### Changed

- `keel baseline update` refuses to add entries to an action that already has some unless
  `--allow-growth --reason '<why>'` is given; the reason is stored in `.keel/baseline.json`
  and the pull-request guard accepts growth only with such a new note.
- `keel init` picks the target branch from `origin/HEAD`, then `main`/`master`, and only
  then the current branch (it used to record a feature branch when run on one).
- A command that is not installed (exit 127) is reported as "command not found".

### Fixed

- `install.sh` installs both AI SDKs (`keel-review[ai,openai]`), so OpenAI-format providers
  work after installing with it.

## [4.1.0] — 2026-12-31

### Added

- AI actions can use other providers. `ai.provider` takes a preset — `anthropic` (default),
  `openai`, `gemini`, `deepseek`, `qwen`, `kimi`, `zhipu`, `openrouter`, `ollama` — or
  `openai-compatible` / `anthropic-compatible` with your own endpoint. Presets fill in the
  API format, endpoint and key variable from each provider's documentation; every
  provider except `anthropic` needs `ai.model`.
- `ai.base_url` for other regions, gateways and self-hosted servers; `ai.api_key_env: ''`
  for endpoints without a key (Ollama).
- An AI action can override `provider`, `model`, `api_key_env` and `base_url` with `ai:` in
  its frontmatter (for example a cheap model for one rule, a strong one for another).
- `keel sync` gives each AI job exactly the secret its provider needs.
- OpenAI Chat Completions adapter (official `openai` SDK, extra `keel-review[openai]`): it
  asks for `json_schema` output, falls back to `json_object` and plain text when the endpoint
  rejects it, and validates the answer.
- `keel ai test [--action NAME]` sends one tiny request to check the key, endpoint and model.

### Changed

- AI answers are validated strictly: malformed findings make the action error instead of
  being dropped silently.
- Prompt caching and server-side fallbacks are sent only to the official Anthropic endpoint.

## [4.0.0] — 2026-12-31

keel 4 replaces `keel.yml`, presets and implicit rules with documents: `docs/architecture.md`,
`docs/rfc/`, and one `.keel/actions/<name>.md` per check. It is a breaking release; run
`keel migrate` ([guide](docs/migration.md)). The `v3` branch is unchanged and receives
security fixes until 2027-06-30. Design: [RFC 0001](docs/rfc/0001-keel-v4.md).

### Changed (breaking)

- keel is a typed Python package (`keel-review`, command `keel`, Python 3.11+), installed
  with `uv tool`, `pipx` or `install.sh`, instead of a bash script with embedded Python.
- Configuration moved from `keel.yml` to `.keel/config.yml` (repository settings) and
  `.keel/actions/*.md` (checks). There are no presets, no built-in actions and no implicit
  rules.
- Generated workflows pin the keel Action and every third-party action to a full commit
  SHA instead of the moving `@v3` branch.
- The formatting hook is opt-in (`format_hook`, default `off`).
- `keel sync --github` no longer changes secret-scanning settings.

### Removed

- The Copier template, `.keel/bin/keel`, `.keel/answers.yml`, `.keel/schema.json`,
  `.keel/required-checks.txt`, the reusable workflows (`pr-title`, `pr-contract`,
  `ci-guards`, `secrets`, `ratchets`, `architecture`, `go`, `node`, `python`) and the
  `components` mechanism. Generated files such as `CODEOWNERS`, `dependabot.yml` or
  `docs/standards/` stay in your repository but are no longer managed.

### Added

- Actions as documents: one `.keel/actions/<name>.md` per check (frontmatter `title`,
  `when: [push, pr, hotfix]`, `block`, `paths`, `branches`, `skip_labels`, `timeout`,
  `run`, `dir`). No built-in actions, presets or implicit rules.
- `keel check [--stage push|pr|hotfix] [--action NAME]` runs them locally or in CI and gives
  commands `KEEL_STAGE`, `KEEL_BASE_REF`, `KEEL_TARGET_BRANCH`, `KEEL_CHANGED_FILES`,
  `KEEL_CHANGED_FILES_PATH`, `KEEL_LABELS` and `KEEL_FINDINGS_FILE` for incremental checks;
  GitHub annotations and a job summary in Actions; `--json` for machines.
- Findings protocol (JSON) and `.keel/baseline.json`: accepted debt per action, recorded with
  `keel baseline update`, shrunk with `keel baseline prune`; pull requests that add entries
  for an existing action fail.
- `keel arch-check`: module dependencies (`may_import`) and forbidden imports from the
  `keel:modules` block of `docs/architecture.md`, for Go, TypeScript/JavaScript and Python.
  Python relative imports (`from ..db import x`) are resolved, closing the v3 bypass.
- `keel sync` writes `.github/workflows/keel.yml` (one job per action, one `verify` gate
  for branch rulesets), `.keel/ruleset.json` and the local `pre-push` hook (only actions
  with `when: push`). `keel sync --github` applies the ruleset and merge settings and, without
  admin rights or on plans without rulesets, explains what is missing instead of failing.
- `.keel/config.yml`: several target branches (`branches: [dev, main]`), merge methods
  (`squash`, `merge`, `rebase`), optional linear history, approvals, hotfix branch prefix.
- Hotfix flow: branches starting with `hotfix/` (configurable) run only actions with
  `when: hotfix`; after such a pull request merges, a `hotfix-followup` job opens an issue
  listing the checks that were skipped.
- `action.yml`: the GitHub Action the generated workflow uses. It installs keel from its own
  `uv.lock`. Generated workflows pin it by full commit SHA (`keel.pin: sha`, default) or tag.
- AI review for actions without `run:`: the model reads the action document,
  `docs/architecture.md` and accepted RFCs and reviews only the diff (restricted to the
  action's `paths`), answering with structured JSON (verdict, findings with file and line).
  AI actions only warn unless `block: true`. Without the API key secret they report
  "skipped" instead of failing. Providers sit behind an interface; the default is Anthropic
  (`claude-sonnet-5-5`, configurable under `ai:`) via the official SDK, with prompt caching
  and server-side refusal fallbacks. Large diffs and documents are truncated
  (`ai.max_diff_chars`, `ai.max_doc_chars`) and the truncation is reported.
- `keel init`: `.keel/config.yml`, `docs/architecture.md` (technical design template with a
  machine-readable `keel:modules` block), `docs/rfc/0000-template.md`, `.keel/actions/` and a
  marked keel block in `AGENTS.md` / `CLAUDE.md`. Existing files are never overwritten,
  `--dry-run` previews, reruns change nothing, and a failure rolls back every file it wrote.
- `keel rfc new|list|show|status`, `keel action list|new|show|edit|rm|rename`.
- `keel update [VERSION]` pins a release (version and commit SHA) and re-syncs.
- `keel migrate` converts a v3 `keel.yml`: preset and explicit rules (regex → `keel scan`,
  path-immutable / co-change / root-guard → git scripts), custom `run` actions, language CI
  jobs, architecture modules and forbid rules, the target branch, commit-lint and
  pr-contract. Anything else is listed with what to do instead; `--prune` deletes v3 files.
- `keel scan`: a regex check (single-line or `--multiline`) that emits findings.
- Optional Claude Code formatting hook (`format_hook: off | changed-lines | file`, default
  off); `changed-lines` formats only the lines changed against HEAD.
- Quality gates for keel itself: ruff, mypy (strict), pytest with a 90% branch-coverage
  gate on Linux and macOS for Python 3.11–3.14, actionlint and zizmor, CodeQL, OpenSSF
  Scorecard, Dependabot for GitHub Actions and uv. Every third-party action is pinned to
  a full commit SHA.

### Fixed (issues found in the keel 3.0 review)

- Python relative imports no longer bypass architecture rules.
- `Dockerfile.*` globs no longer treat `Dockerfile.dockerignore` as a Dockerfile (there is
  no built-in Dockerfile rule; the hadolint example filters ignore files).
- `keel init` never overwrites `AGENTS.md`, `.claude/settings.json` or other existing
  files, and leaves nothing half-installed when it fails.
- One target branch, squash-only and linear history are no longer hard-coded; missing
  ruleset permissions produce instructions instead of a bare error.
- Rules can span lines (`keel scan --multiline`), custom commands can feed the baseline
  (findings protocol), and every action can be exempted by target branch or PR label.
- All repository references point to `neobangllc/keel`.

### Fixed since 4.0.0-rc.1

- `keel migrate` no longer reports the opt-in v3 `release` component as enabled when
  `keel.yml` has no `components:` list.
- The hotfix follow-up issue shows multi-line `run:` commands as one short line.

### Security

- GitHub artifact attestations for every release artifact; `install.sh` verifies
  SHA-256 and, with the GitHub CLI, the attestation.
- Least-privilege workflow permissions, CodeQL, OpenSSF Scorecard, zizmor and actionlint in
  CI, Dependabot for GitHub Actions and Python dependencies.

## [4.0.0-rc.1] — 2026-12-31

Release candidate for 4.0.0; its changes are listed under 4.0.0.

## [3.0.0] — 2026-12-24

keel 3.0 is the **code review layer** only: whether a pull request can merge.
Sending notifications and watching production moved to keel-stack. This is a
breaking release; the `v2` branch stays frozen at 2.3.0 for projects that have
not upgraded. Upgrade guide: [docs/migration.md](docs/migration.md#keel-2x-to-3x).

### Removed (breaking)

- Notifications: the `notify:` section (`provider`, `on_main_fail`, `routes`,
  `retries`), `.github/workflows/notify.yml`, the default-branch `notify-failure` job,
  the `feishu-alerts` / `slack-alerts` presets, and `keel notify-test` (now prints a
  hint and exits 2). Main-branch CI failures are reported by keel-stack, which
  receives GitHub `workflow_run` webhooks.
- Production checks: the `production-service` preset, the `probes` component and
  `probes:` section (`keel check --probes`, `--heartbeat`, `--state`, `--dry-run`),
  `.github/workflows/post-deploy-verify.yml` (health probes, Sentry new-issue gate,
  PromQL gate, smoke command), and the deploy / verify / rollback / alert / Grafana /
  Sentry steps of the release workflow, with the `release:` section of `keel.yml`.
- keel-stack integration: the `service:` section and everything generated from it
  (`ops/health.yml`, `ops/keel-alert-rules.yml`), `service.keel_stack.plan_in_ci`
  and `.github/workflows/keel-stack-plan.yml`.
- Copier questions for the removed features (`alert_provider`, `notify_on_main_fail*`,
  `release_*` post-deploy settings, `service_name`, `sentry_*`, `keel_stack_*`).

### Changed

- Generated workflows reference keel's reusable workflows at `@v3` (new branch that
  tracks 3.x). `v2` is not moved any more.
- The `release` component now only computes the next monotonic semantic version,
  tags it and publishes a GitHub Release. Trigger deployments from the
  `release: published` event.
- Removed settings, presets and components in `keel.yml` fail `keel check` /
  `keel sync` with an error that names them and points to keel-stack, instead of
  being ignored.
- `keel update` from 2.x removes the files keel 2.x generated for notifications and
  production checks (`probes.yml`, `keel-stack-plan.yml`, `notify.yml`,
  `post-deploy-verify.yml`, `ops/health.yml`, `ops/keel-alert-rules.yml`; only those
  still carrying keel's "Generated by keel" header), lists them, and warns about
  removed `keel.yml` settings. It drops the `probes` component from the answers so
  Copier keeps the rest of the component list. `keel sync` performs the same cleanup.

### Kept

- Language presets and their code-level rules (`go-backend`, `node-web`,
  `python-service`, `docker-service`, `observability`), `strict-pr`, the `verify`
  gate, `ci-guards`, draft skipping, GitHub ruleset sync, `actions:`,
  `architecture` (modules, `AGENTS.md`, `forbid`), `rules:`, baselines
  (`--baseline` / `--prune`), the `keel.yml` schema and `keel update`.

## [2.3.0] — 2026-12-23

### Added

- `keel.yml` is the single description of a service; `keel sync` generates keel-stack's
  `health.yml` from the `service` block (default `ops/health.yml`, `service.health_file`;
  `false` turns it off). New `service` fields: `namespace`, `kind` (api|worker|cron),
  `tier`, `level`, `owner`, `runbook`, `base_url`, `probes`, `alert_route`, `providers`,
  `objectives`, `dependencies`, `heartbeats`, `context`, `health_file`. Existing fields
  are reused (`name`, `health_path`/`ready_path`, `slo.alert_route`, `release.health_url`,
  `observability.sentry_release` → `context.deploy_markers`).
  The file carries a "Generated by keel" header and `generated_by`
  (health schema 1.1, read by keel-stack v0.4.0 or later); keel never overwrites a hand-written file, `keel check` fails when
  the file is out of date, and `keel status` reports it as drift. The self-test validates
  every generated file against a vendored copy of keel-stack's schema.
- Managed post-deploy verification: `post-deploy-verify.yml` gains a Sentry new-issue
  gate (`sentry-*` inputs, `sentry_auth_token` secret). After the health / readiness
  probes it watches the release for `sentry-window-minutes` (default 10) and fails when
  more than `sentry-max-new-issues` (default 0) unresolved issues were first seen in it;
  the release workflow then rolls back and sends a P0 alert. No Prometheus needed; the
  PromQL gate stays optional. The release template turns it on when
  `service.providers.errors` is `sentry` (`observability.verify_sentry`,
  `verify_sentry_minutes`, `verify_sentry_max_new_issues`; `POST_DEPLOY_SENTRY_*`
  variables override, `POST_DEPLOY_SENTRY_GATE=false` skips it) and checks the Sentry
  credentials before deploying.
- Optional `keel-stack plan --fail-on drift` CI check: `service.keel_stack.plan_in_ci`
  (default `false`) renders `.github/workflows/keel-stack-plan.yml`, which installs
  keel-stack `v0.4.0` (`service.keel_stack.ref`); `keel init` asks for it (`keel_stack_plan`).
  keel-stack is a private repository: the job needs a `KEEL_STACK_TOKEN` secret with
  read access to it.

### Changed

- The release workflow registers the Sentry / GlitchTip release in the deploy job
  (was: after promotion), in the project health.yml names
  (`service.providers.errors.project`, default `service.name`), so keel-stack sees the
  deploy marker it needs for level L3. The `SENTRY_PROJECT` secret is used only when
  keel.yml declares no Sentry errors provider. `SENTRY_URL` defaults to
  `https://sentry.io`, and `SENTRY_ORG` may be a repository variable.
- Sentry releases are named `<service.name>@<version>` (`billing-api@1.4.0` for tag
  `v1.4.0`; was: the tag). The deploy webhook payload carries it as `sentry_release`, so
  the application can report the same release to Sentry.
- With a `service` block in `keel.yml`, `keel sync` now also writes `ops/health.yml`
  (set `service.health_file: false` to opt out). `service.health_path` / `ready_path`
  accept `null` for "no probe".
- `post-deploy-verify.yml` job timeout is 45 minutes (was 10) to fit the Sentry watch window.
- Contributors: the self-test needs `jsonschema`
  (`uv run --no-project --with pyyaml --with jsonschema -- bash tests/run.sh`).

## [2.2.0] — 2026-12-22

### Added

- Single declarative root configuration (`keel.yml`) + JSON Schema + Built-in Presets:
  - Consolidated project configuration into root `keel.yml` (project-owned, with `# yaml-language-server: $schema=.keel/schema.json`) and `.keel/schema.json` (JSON Schema Draft-07) for IDE autocompletion and strict validation.
  - Unified monotonic baseline `.keel/baselines.txt` storing both `arch|` and `rule|` debt entries in one file.
  - Nine built-in presets (`go-backend`, `node-web`, `python-service`, `docker-service`, `observability`, `strict-pr`, `feishu-alerts`, `slack-alerts`, `production-service`) shared identically by the local CLI and GitHub Actions workflows, with per-rule overrides in `keel.yml`.
- Docker service & observability contracts (`keel` × `keel-stack` decoupled handshake):
  - `docker-service` preset with multi-stage Dockerfile static checker (`dockerfile-healthcheck` and `dockerfile-non-root`), integrated with `.keel/baselines.txt`.
  - `observability` preset enforcing low-cardinality Metrics labels (`no-high-cardinality-metrics`, allowing Trace Attributes / Log Fields / Error Tags) and structured logging, plus vendor-agnostic observability standards (`/healthz`, `/readyz`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, `SENTRY_DSN`, `X-Trace-Id`, SourceMap stripping) in `AGENTS.md`, `PROJECT.md`, and `INCIDENT_RESPONSE.md`.
  - Optional `service:` block in `keel.yml` & `.keel/schema.json` (`health_path`, `ready_path`, `slo`, `observability`) with `keel sync` exporting Prometheus/VictoriaMetrics alert rules to `ops/keel-alert-rules.yml`.
  - Upgraded `.github/workflows/post-deploy-verify.yml` with optional `ready-url` and PromQL SLO gate (`promql-url`, `promql-query`, `promql-max-value`, `promql-wait-seconds`, `promql_token` secret).
  - Upgraded `release.yml` with optional zero-dependency Grafana deployment annotations (`GRAFANA_URL`/`GRAFANA_API_TOKEN`) and GlitchTip/Sentry release reporting (`SENTRY_*`).
- Streamlined 6-command CLI DX (with full v2.x compatibility commands retained):
  - `keel init [--preset p1,p2]` (auto-detects root languages and GitHub repo), `keel sync [--github] [--dry-run]` (validates `keel.yml`, regenerates workflows, scaffolds missing `<path>/AGENTS.md` module guides, optionally syncs GitHub ruleset), `keel check [--baseline | --prune | --strict-prune] [--only ...] [--probes] [--dry-run]`, `keel notify-test [--route ...] [--dry-run]`, `keel update`, and `keel status` (includes baseline debt counts and `keel.yml` sync drift detection).
- Extensible Custom GitHub Actions (`actions:` in `keel.yml`):
  - Declare inline `run` commands or reusable `uses` workflows with optional `dir`, `paths` filtering, `required` (true/false), and `timeout`; wired automatically into `.github/workflows/keel.yml` and the `verify` aggregate gate.
- Executable Architecture Boundaries (`architecture` component):
  - Zero-dependency Python3 static import boundary checker supporting Go, TypeScript/JS (with relative path normalization), and Python (`ast`), plus reusable `.github/workflows/architecture.yml`.
- Extensible Constraints Engine (`ratchets` component):
  - Supports four constraint types in `keel.yml` (`pattern`, `path-immutable`, `co-change`, `root-guard`) plus reusable `.github/workflows/ratchets.yml`.
- Reliable Notification Layer (`.github/workflows/notify.yml` + `keel notify-test`):
  - Exponential backoff retries (network, 5xx, 429), strict Feishu JSON receipt validation (`code == 0` or `StatusCode == 0`), optional Feishu HMAC-SHA256 signing (`FEISHU_SIGN_SECRET`), `ALERT_WEBHOOK_FALLBACK` failover, and GitHub Step Summary receipts.
  - Unified across default-branch CI failure P0 alerts in `keel.yml` (`notify-failure`), controlled release/rollback alerts in `release.yml`, and synthetic probes in `probes.yml`.
- Layered AI context, Issue Forms, PR Contract, Single-Gate CI, Controlled Release, and Synthetic Probes:
  - Project-owned `docs/ARCHITECTURE_MAP.md` (< 50 lines) and module `<path>/AGENTS.md` guides; updated `docs/standards/TESTING.md` and root `AGENTS.md`.
  - `issue-templates` and `pr-contract` components + reusable `.github/workflows/pr-contract.yml`.
  - Single `verify` aggregate gate (`aggregate_gate: true`), draft PR skipping (`skip_draft: true`), and reusable `.github/workflows/ci-guards.yml` workflow timeout checks.
  - Opt-in `release` component (`.github/workflows/release.yml` + `.github/workflows/post-deploy-verify.yml`) and `probes` component (`.github/workflows/probes.yml` reading `probes:` from `keel.yml`).

### Fixed

- `keel <command> --help` now prints the usage. Before, the flag was rejected
  as an unknown option, and `keel update --help` passed it to Copier as a REF.
- `keel status` reported git hooks as missing in a linked worktree or when
  `core.hooksPath` is set. It now asks git where the `pre-commit` hook lives.

## [2.1.2] — 2026-10-08

### Fixed

- `node.yml`: the `audit` job picked the package manager from the lock files
  with pnpm first, while the `check` job honours `package-manager` (npm first
  when detecting). With several lock files the audit could scan a stale one.
  Both jobs now use the same detection, and warn when a directory contains
  more than one lock file.

## [2.1.1] — 2026-10-08

### Fixed

- `keel update` (and `config`, `enable`, …) could end with
  `syntax error near unexpected token` when the update replaced
  `.keel/bin/keel` while it was running. The update itself had completed.
  Updating from 2.1.0 or earlier still shows the message once, because the old
  CLI is the one running.

## [2.1.0] — 2026-10-08

### Changed

- All generated standards documents, the PR template and generated comments are
  now in English (previously Simplified Chinese). `keel update` merges the new
  text like any upstream change; local edits are kept, but heavily edited
  documents may need conflicts resolved by hand.

### Added

- `backend` component (on by default): API design, database and incident
  response documents, plus the API, database, ownership and money rules in
  `AGENTS.md` and the PR template. Turn it off for libraries, CLIs and other
  projects without a service: `keel disable backend`. It is stored as its own
  answer, so installations from 2.0 keep these documents on update.
- Release assets: every release attaches the CLI and a `SHA256SUMS` file, and
  `install.sh` installs the latest release and verifies its checksum
  (`KEEL_VERSION` pins a release; `KEEL_REF` installs from a branch without
  verification).

### Fixed

- `ONBOARDING.md` pointed Node users to `.copier-answers.yml` instead of
  `.keel/answers.yml`.

## [2.0.0] — 2026-10-07

The project is renamed from **dev-standards** to **keel**. See
[docs/migration.md](docs/migration.md) for upgrading a 1.x installation.

### Added

- `keel` CLI (single bash script, also shipped as `.keel/bin/keel` in every
  project): `init`, `status`, `doctor`, `config`, `components`, `enable`,
  `disable`, `set`, `add`, `remove`, `update`, `hooks`, `github`,
  `lint-commit`.
- Selectable components at install time — `docs`, `ci`, `commit-lint`,
  `secrets`, `hooks`, `github`, `pr-template`, `codeowners`, `dependabot`,
  `security-policy`, `editorconfig`, `gitignore`, `ai`. Disabling a component
  removes its files; enabling it brings them back.
- `install.sh` installs the CLI to `~/.local/bin`.
- Reusable workflows: `vuln-blocking` / `audit-blocking` inputs (audits are
  non-blocking by default); `go.yml` supports golangci-lint v1 and v2;
  `node.yml` accepts an explicit `package-manager`.
- Open-source project files: contributing guide, code of conduct, security
  policy, issue and pull request templates, release workflow.

### Changed

- Generated files live under `.keel/`: answers in `.keel/answers.yml`,
  required checks in `.keel/required-checks.txt`, CLI in `.keel/bin/keel`.
- The generated workflow is `.github/workflows/keel.yml` and references the
  reusable workflows as `brizenchi/keel/.github/workflows/*.yml@v2`.
- The GitHub ruleset created by `keel github` is named `keel`.

### Removed

- `.standards/bin/setup-github` (now `keel github`) and
  `.standards/bin/check-commit-msg.sh` (now `keel lint-commit`).
- The `ai_rules` question (now the `ai` component).

## [1.0.0] — 2026-10-07

Released as **dev-standards**.

### Added

- Copier template: standards documents, AGENTS.md / CLAUDE.md, Claude Code
  hooks, lefthook (gitleaks + formatters), PR template, CODEOWNERS, Dependabot,
  SECURITY.md, `.standards/bin/setup-github`, `.standards/bin/check-commit-msg.sh`.
- Reusable workflows: `pr-title`, `secrets`, `go`, `node`, `python`.
- `install.sh` one-command installer.

[Unreleased]: https://github.com/neobangllc/keel/compare/v4.3.0...HEAD
[4.3.0]: https://github.com/neobangllc/keel/compare/v4.2.0...v4.3.0
[4.2.0]: https://github.com/neobangllc/keel/compare/v4.1.0...v4.2.0
[4.1.0]: https://github.com/neobangllc/keel/compare/v4.0.0...v4.1.0
[4.0.0]: https://github.com/neobangllc/keel/compare/v3.0.0...v4.0.0
[4.0.0-rc.1]: https://github.com/neobangllc/keel/releases/tag/v4.0.0-rc.1
[3.0.0]: https://github.com/neobangllc/keel/compare/v2.3.0...v3.0.0
[2.3.0]: https://github.com/neobangllc/keel/compare/v2.2.0...v2.3.0
[2.2.0]: https://github.com/neobangllc/keel/compare/v2.1.2...v2.2.0
[2.1.2]: https://github.com/neobangllc/keel/compare/v2.1.1...v2.1.2
[2.1.1]: https://github.com/neobangllc/keel/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/neobangllc/keel/compare/v2.0.0...v2.1.0
[2.0.0]: https://github.com/neobangllc/keel/compare/v1.0.0...v2.0.0
[1.0.0]: https://github.com/neobangllc/keel/releases/tag/v1.0.0
