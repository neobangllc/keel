# Architecture

keel is a command-line tool and a GitHub Action. It reads documents from the repository
it runs in (`.keel/actions/*.md`, `.keel/config.yml`, `docs/architecture.md`,
`docs/rfc/*.md`), runs checks, and generates CI configuration. This file describes keel's
own design; keel checks itself against it (see `.keel/actions/`).

## Context

- Users: developers and AI assistants working in a Git repository, and CI.
- keel only reviews code. It sends no notifications and watches no production systems
  (that is keel-stack's job).
- Must run on Linux and macOS, Python 3.11+, with `git` as the only system dependency.
  The core needs only PyYAML; the Anthropic and OpenAI SDKs are optional extras (`keel-review[ai]`, `keel-review[openai]`).
- Deterministic: the same files produce the same generated output; no network access
  except `keel sync --github`, `keel update`, the AI provider and release lookups.

## Layers

| Layer | Modules | Responsibility | May depend on |
| --- | --- | --- | --- |
| CLI | `cli.py`, `__main__.py` | argument parsing, printing, exit codes | everything |
| Commands | `scaffold`, `manage`, `migrate`, `update`, `hotfix`, `scan`, `facts`, `catalog`, `setup_status` | one user-facing command each (`facts` backs `inspect`, `arch modules` and `action suggest`) | core, arch, sync |
| Features | `arch/`, `ai/`, `sync/` | architecture check, AI review, workflow/hook/ruleset generation | core (ai: also arch) |
| Core | `providers`, `actions`, `config`, `context`, `runner`, `check`, `report`, `findings`, `repo`, `globs`, `frontmatter`, `fsplan`, `rfc`, `release`, `templates`, `pins`, `errors` | document models, stage detection, running actions, findings and baseline | (nothing above) |

## Dependency rules

- Core never imports a feature, a command or the CLI.
- Features do not import each other, except `ai` reading `arch.model.ARCH_DOC`.
- The Anthropic SDK is imported only inside `keel/ai/anthropic_provider.py`, the OpenAI SDK
  only inside `keel/ai/openai_provider.py`. Provider presets (`providers.py`) are plain data
  in the core, so configuration and `keel sync` can use them without the SDKs.
- Every file keel writes into a user repository goes through `fsplan.Plan` (never
  overwrite user files; all-or-nothing) or is a file keel owns and regenerates
  (`.github/workflows/keel.yml`, `.keel/ruleset.json`, the pre-push hook).

## Technology choices

- Python 3.11+, src layout, `hatchling` build, `uv` for development and in the GitHub Action
  (installs from `uv.lock`, so CI runs exactly the released dependency versions).
- `argparse` and the standard library instead of CLI/HTTP frameworks: fewer dependencies
  to audit. GitHub REST calls use `urllib`.
- Quality: ruff, mypy `--strict`, pytest with fixture Git repositories, 90% branch
  coverage gate, actionlint on generated workflows.
- Design decisions: [RFC 0001](rfc/0001-keel-v4.md).

## Modules and dependencies (machine-readable)

<!-- keel:modules -->
```yaml
python_roots: [src]
modules:
  - name: cli
    paths: [src/keel/cli.py, src/keel/__main__.py]
  - name: commands
    paths: [src/keel/scaffold.py, src/keel/manage.py, src/keel/migrate.py, src/keel/update.py,
            src/keel/hotfix.py, src/keel/scan.py, src/keel/facts.py, src/keel/catalog.py,
            src/keel/setup_status.py]
    may_import: [core, arch, sync]
  - name: arch
    paths: [src/keel/arch]
    may_import: [core]
  - name: ai
    paths: [src/keel/ai]
    may_import: [core, arch]
  - name: sync
    paths: [src/keel/sync]
    may_import: [core]
  - name: core
    paths: [src/keel/actions.py, src/keel/config.py, src/keel/context.py, src/keel/runner.py,
            src/keel/check.py, src/keel/report.py, src/keel/findings.py, src/keel/repo.py,
            src/keel/globs.py, src/keel/frontmatter.py, src/keel/fsplan.py, src/keel/rfc.py,
            src/keel/release.py, src/keel/templates.py, src/keel/pins.py, src/keel/errors.py,
            src/keel/providers.py,
            src/keel/__init__.py]
    may_import: []
forbid:
  - id: sdk-only-in-provider
    from: ["src/keel/**"]
    exclude: ["src/keel/ai/anthropic_provider.py"]
    import: [anthropic]
    reason: Only the Anthropic provider may import the optional SDK.
  - id: openai-sdk-only-in-adapter
    from: ["src/keel/**"]
    exclude: ["src/keel/ai/openai_provider.py", "tests/**"]
    import: [openai]
    reason: Only the OpenAI-format adapter may import the optional openai SDK.
```
<!-- /keel:modules -->
