# Claude Code guide

<!-- keel:start -->
## Before changing code

1. Read `docs/architecture.md`: layers, modules, dependency rules and technology choices.
2. Read the accepted RFCs in `docs/rfc/` (`keel rfc list`); drafts are proposals, not rules.
3. The checks this repository enforces are in `.keel/actions/*.md`; each file explains its rule.
   Run them locally with `keel check` before pushing.
4. A change that does not fit the architecture or an accepted RFC needs a new RFC first
   (`keel rfc new '<title>'`), not a workaround.

## Setting up or changing keel

Run `keel guide agent` and follow it; `keel setup status` shows the next step.
<!-- keel:end -->
