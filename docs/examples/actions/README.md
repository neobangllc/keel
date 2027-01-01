# Example actions

These documents ship with keel as its **action catalog**. Use them from the command line:

```bash
keel action catalog                       # list them
keel action suggest                       # the ones that fit this repository, with real commands filled in
keel action new tests --from tests        # create .keel/actions/tests.md from the catalog
```

You can also copy a file into `.keel/actions/` by hand. `keel init` never installs these.

| File | Kind | What it checks |
| --- | --- | --- |
| [sql-safety.md](sql-safety.md) | command (`keel scan`) | SQL built by string formatting, across lines |
| [architecture.md](architecture.md) | command (`keel arch-check`) | imports follow `docs/architecture.md` |
| [implementation-review.md](implementation-review.md) | AI | changes follow the architecture and accepted RFCs |
| [tests.md](tests.md) | command | the test suite |
| [lint.md](lint.md) | command | the project's linter |
| [format-check.md](format-check.md) | command | formatting is clean |
| [typecheck.md](typecheck.md) | command | the code type-checks |
| [migrations-immutable.md](migrations-immutable.md) | command | committed migrations are never edited |
| [lint-changed-python.md](lint-changed-python.md) | command | ruff on changed Python files only (incremental) |
| [semgrep.md](semgrep.md) | command + findings | semgrep rules, with baseline support |
| [trivy.md](trivy.md) | command | vulnerable dependencies, secrets and misconfiguration |
| [hadolint.md](hadolint.md) | command | Dockerfile best practices (not `.dockerignore` files) |
| [gitleaks.md](gitleaks.md) | command | secrets in the commits of the change |
| [pr-title.md](pr-title.md) | command | Conventional Commits pull request titles |
| [pr-description.md](pr-description.md) | command | pull request description sections and issue link |
