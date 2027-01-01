<div align="center">

# keel

**Code review gates for Git repositories: an architecture document, RFCs, and one Markdown file per check.**

[![CI](https://github.com/neobangllc/keel/actions/workflows/ci.yml/badge.svg)](https://github.com/neobangllc/keel/actions/workflows/ci.yml)
[![keel](https://github.com/neobangllc/keel/actions/workflows/keel.yml/badge.svg)](https://github.com/neobangllc/keel/actions/workflows/keel.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/neobangllc/keel/badge)](https://scorecard.dev/viewer/?uri=github.com/neobangllc/keel)
[![Release](https://img.shields.io/github/v/release/neobangllc/keel?sort=semver&include_prereleases)](https://github.com/neobangllc/keel/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

English · [简体中文](README.zh-CN.md)

</div>

keel decides whether a change may merge, and nothing else (notifications and production
checks belong to keel-stack). It works from documents in your repository:

- **`docs/architecture.md`** — the technical design: layers, modules, dependency
  direction, technology choices. People and AI assistants read it before writing code.
- **`docs/rfc/`** — design decisions. Accepted RFCs are rules; drafts are proposals.
- **`.keel/actions/<name>.md`** — one file per check. With `run:` it runs a command; without
  it, an AI reviews the diff against the file's text, the architecture and accepted RFCs.

There are no built-in checks, presets or hidden rules: the repository checks exactly what
its action files say.

```markdown
---
title: Unit tests
when: [push, pr, hotfix]   # pre-push hook, pull requests, hotfix pull requests
block: true
paths: ["src/**"]
run: uv run pytest -q
---

All tests pass. Failures block the pull request.
```

## Using keel

### 1. Set up once

The easiest way: install keel, open the repository in your coding agent (Claude Code,
Codex, Cursor, …) and say *"Set up keel in this repository. Run `keel guide agent` and
follow it."* The agent inspects the repository, drafts the technical design, proposes
checks, records existing problems in a baseline and opens a pull request; you confirm the
design rules and the checks. See [Let your coding agent set up keel](docs/agent-setup.md).

By hand it is the same commands; `keel setup status` always tells you the next one:

```bash
uv tool install 'keel-review[ai,openai]'
keel setup status                           # checklist + the single next step
keel init                                   # architecture doc, RFC template, .keel/, AGENTS.md/CLAUDE.md block
keel inspect                                # languages, existing commands, CI, modules (read-only)
keel arch modules --draft                   # modules and imports today → write docs/architecture.md
keel action suggest                         # checks that fit, with your real commands filled in
keel action new tests --from tests          # add the ones you want
keel baseline init                          # record existing problems; only new ones fail
keel sync                                   # .github/workflows/keel.yml, .keel/ruleset.json, pre-push hook
```

`keel init` never overwrites a file you have. See also [Getting started](docs/getting-started.md).

### 2. What happens automatically

| When | What runs |
| --- | --- |
| you write code | you and your AI assistant follow `docs/architecture.md` and accepted RFCs (`AGENTS.md` / `CLAUDE.md` say so) |
| `git push` | actions with `when: push` — keep these fast (pre-push hook) |
| pull request | actions with `when: pr` — all checks and tests; one required `verify` check |
| hotfix pull request (`hotfix/…`) | only actions with `when: hotfix`; after merging, an issue lists the skipped checks |

### 3. Change the checks

```bash
keel action suggest | catalog               # what fits / everything keel ships
keel action new <name> --from <entry>       # or: keel action new <name> --run '<command>'
keel action edit <name> | rm <name>
keel baseline init --action <name>          # a new check may start with a baseline
keel sync                                   # after every change to .keel/
keel rfc new '<title>'                      # design changes start with an RFC
```

## Highlights

- **Incremental checks**: commands get `KEEL_STAGE`, `KEEL_BASE_REF`, `KEEL_CHANGED_FILES`,
  `KEEL_TARGET_BRANCH`, `KEEL_LABELS`, `KEEL_FINDINGS_FILE`.
- **Exemptions**: `paths`, `branches` (target branches) and `skip_labels` on every action.
- **AI review with your choice of model**: Anthropic by default (`claude-sonnet-5-5`), or
  OpenAI, Gemini, DeepSeek, Qwen, Kimi, GLM, OpenRouter, a local Ollama, or any
  OpenAI/Anthropic-compatible endpoint — globally or per action. Warns by default,
  `block: true` to gate, skipped when no key is configured; `keel ai test` checks the setup.
  Only the diff and the relevant documents are sent, within size budgets.
- **Deterministic helpers** you opt into: `keel arch-check` (module dependencies for Go,
  TS/JS and Python, relative imports resolved) and `keel scan` (single- or multi-line regex).
- **Baseline that only shrinks**: commands may report findings (JSON); known debt is
  recorded in `.keel/baseline.json`, new findings fail.
- **Your branch model**: several protected branches (`[dev, main]`), any merge methods,
  optional linear history; clear instructions when rulesets cannot be applied.
- **Supply chain**: generated workflows pin keel and every action to a full commit SHA;
  keel installs from its own lockfile; releases carry GitHub artifact attestations.

## AI providers

```yaml
# .keel/config.yml
ai:
  provider: deepseek        # anthropic (default) · openai · gemini · deepseek · qwen · kimi · zhipu
  model: deepseek-chat      # · openrouter · ollama · openai-compatible · anthropic-compatible
```

Add the key as a GitHub secret named like the provider's variable (`DEEPSEEK_API_KEY`),
run `keel sync`, and check with `keel ai test`. An action can pick its own model with `ai:`
in its frontmatter. Endpoints, key variables and examples (DeepSeek, local Ollama, one
action on another model): [AI review → Providers](docs/ai-review.md#providers).

## Install

```bash
uv tool install keel-review
pipx install keel-review
curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | sh                    # latest release
curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | KEEL_VERSION=X.Y.Z sh  # pinned
```

`install.sh` downloads the wheel from the GitHub release, verifies its SHA-256 and, when the
GitHub CLI is available, its attestation. Requires Python 3.11+ and `git`.
Until the package is on PyPI, use `install.sh` or
`uv tool install "keel-review[ai,openai] @ https://github.com/neobangllc/keel/releases/download/vX.Y.Z/keel_review-X.Y.Z-py3-none-any.whl"` (replace X.Y.Z with a version from the [releases](https://github.com/neobangllc/keel/releases)).

## Documentation

[docs/](docs/README.md): [action format](docs/actions.md) ·
[configuration](docs/configuration.md) · [CLI](docs/cli.md) ·
[GitHub integration](docs/github.md) · [AI review](docs/ai-review.md) ·
[architecture check](docs/architecture-check.md) · [findings and baseline](docs/findings.md) ·
[examples](docs/examples/actions/) · [migrating from v3](docs/migration.md) ·
[versioning](docs/versioning.md)

keel checks itself with keel: see [.keel/actions](.keel/actions/) and
[docs/architecture.md](docs/architecture.md).

## Contributing and security

[CONTRIBUTING.md](CONTRIBUTING.md) · [Code of Conduct](CODE_OF_CONDUCT.md) ·
[Security policy](SECURITY.md) · [Changelog](CHANGELOG.md)

## License

[MIT](LICENSE)
