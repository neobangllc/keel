# Security Policy

## Supported versions

| Version | Supported |
| --- | --- |
| 4.x | ✅ |
| 3.x | Security fixes only, until 2027-06-30 (`v3` branch) |
| ≤ 2.x | ❌ |

## Reporting a vulnerability

Please **do not** open a public issue. Report privately via
[GitHub private vulnerability reporting](https://github.com/neobangllc/keel/security/advisories/new).

Relevant areas:

- the `keel` CLI: it runs the commands declared in `.keel/actions/*.md`, calls the
  GitHub API with your credentials (`keel sync --github`) and sends diffs to the
  configured AI provider for actions without `run:`;
- the GitHub Action (`action.yml`) and the workflow `keel sync` generates, which run in
  other projects' CI;
- the generated `pre-push` hook and the optional formatting hook;
- `install.sh` and the release artifacts.

We aim to acknowledge reports within 3 working days and to release a fix for confirmed
high-severity issues within 14 days.

## Verifying releases

Every release artifact (wheel, sdist, `install.sh`) carries a GitHub artifact
attestation. Verify one with:

```bash
gh attestation verify keel_review-4.0.0-py3-none-any.whl --repo neobangllc/keel
```
