# Contributing to keel

Thanks for helping. keel is small on purpose: a typed Python package, a GitHub Action
(`action.yml`) and documentation. Changes should keep it that way.

## Ground rules

- **Documents are the API.** The action format, `.keel/config.yml`, the findings protocol,
  CLI options and the generated workflow are public; follow [versioning](docs/versioning.md)
  and the deprecation policy. Breaking changes need a major version and a migration note.
- **No built-in rules.** keel runs what the repository declares. Generic helpers
  (`arch-check`, `scan`) are opt-in commands, never implicit checks.
- **Never overwrite user files.** Writes go through `keel.fsplan.Plan` (skip existing,
  marked blocks, all-or-nothing) unless keel owns the file.
- **Few dependencies.** The core depends on PyYAML only; the Anthropic SDK is optional.
- **Deterministic output.** Same inputs, same generated files.

## Development

Requirements: [uv](https://docs.astral.sh/uv/) and `git`.

```bash
uv sync                          # creates .venv with dev dependencies
uv run keel check                # keel checks itself: lint, types, tests, architecture, ...
uv run pytest --cov              # tests with the 90% branch-coverage gate
uv run ruff check && uv run ruff format --check
uv run mypy                      # strict
uv run actionlint                # workflows (also run on generated workflows in the tests)
```

Tests live in `tests/`: unit tests, plus integration tests (`@pytest.mark.integration`) that
create throwaway Git repositories and run the real CLI. Add both for behaviour changes.

Layout:

```text
src/keel/            the package (layers in docs/architecture.md)
src/keel/templates/  files keel writes (architecture.md, RFC template, ...)
action.yml           the GitHub Action used by generated workflows
.keel/               keel's own checks (dogfooding)
docs/                user documentation, keel's architecture and RFCs
tests/               unit and integration tests
```

## Pull requests

- Title in Conventional Commits form (`feat(sync): support merge queues`); it is checked.
- Update `CHANGELOG.md` under *Unreleased* (Keep a Changelog) and the docs for
  user-facing changes; keep `README.md` and `README.zh-CN.md` in sync.
- Larger design changes start with an RFC: `uv run keel rfc new '<title>'`.
- CI must be green: `ci` (Linux and macOS, Python 3.11–3.14) and keel's `verify`.

Releasing is described in [docs/versioning.md](docs/versioning.md#release-process-maintainers).
