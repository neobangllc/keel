# Getting started

## 1. Install

```bash
uv tool install keel-review            # recommended
pipx install keel-review               # or with pipx
curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | sh   # from GitHub releases
```

Until keel is published on PyPI, install from a release: `install.sh` downloads the wheel
from GitHub, checks its SHA-256 (and its attestation when `gh` is available) and installs
it with `uv tool` or `pipx`. Pin a version with `KEEL_VERSION=X.Y.Z` (a version from the releases page). Python 3.11+ and
`git` are required.

## 2. Initialize

```bash
cd your-repo
keel init --dry-run      # see what it would create
keel init
```

This creates `docs/architecture.md`, `docs/rfc/0000-template.md`, `.keel/config.yml`,
`.keel/actions/README.md`, and adds a short guide to `AGENTS.md` and `CLAUDE.md` (inside a
marked block; your text is kept). Nothing existing is overwritten.

## 3. Describe the design

Fill in `docs/architecture.md`: layers, modules, dependency rules, technology choices. If
you want imports checked, describe the modules in its `keel:modules` block
([format](architecture-check.md)). Record decisions as RFCs:

```bash
keel rfc new 'Use PostgreSQL for billing'
keel rfc status 1 accepted
```

People and AI assistants read the architecture and accepted RFCs before changing code; AI
review actions check changes against them.

## 4. Add checks

```bash
keel action new lint --run "uvx ruff check ." --when push --when pr
keel action new tests --run "uv run pytest -q" --when pr --when hotfix
keel action new architecture --run "keel arch-check"
keel action new data-access --title "数据访问走 repository 层"   # AI review: edit the body
```

Each command creates `.keel/actions/<name>.md`; edit the frontmatter and body
([format](actions.md)). More in [docs/examples/actions](examples/actions/).

## 5. Run locally

```bash
keel check               # the pr stage (hotfix on hotfix/ branches)
keel check --stage push  # what the pre-push hook runs
keel check --action tests
```

## 6. Generate CI and protect branches

```bash
keel update              # pin the keel release by commit SHA (if init could not)
keel sync                # .github/workflows/keel.yml, .keel/ruleset.json, pre-push hook
git add -A && git commit -m "chore: set up keel"
keel sync --github       # apply the ruleset (needs admin) — or import .keel/ruleset.json
```

Add `ANTHROPIC_API_KEY` under Settings → Secrets and variables → Actions if you use AI
actions; without it they are skipped.
