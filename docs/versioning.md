# Versioning and deprecation

keel follows [Semantic Versioning](https://semver.org/). The public API is:

- the CLI: commands, options, exit codes and `--json` output;
- the action document format, `.keel/config.yml`, the `keel:modules` block, the findings
  protocol and `.keel/baseline.json`;
- the environment variables given to `run:` commands;
- the inputs of the GitHub Action (`action.yml`) and the structure of the generated workflow
  (job names, the `verify` gate).

| Change | Release |
| --- | --- |
| bug fix, docs, dependency update with no behaviour change | patch (4.0.x) |
| new command, option, field or config key; new deprecation warning | minor (4.x.0) |
| removing or changing anything above | major (5.0.0) |

## Deprecation policy

1. A deprecated feature keeps working for **at least one minor release and three months**,
   whichever is longer, and prints a warning naming its replacement.
2. The deprecation is listed under *Deprecated* in `CHANGELOG.md` and in the docs.
3. Removal happens only in the next major release, with a migration guide (and, where
   possible, `keel migrate` support).

## Supported versions

The latest minor release of the current major version gets fixes. The previous major
version gets security fixes for six months after the next major release (keel 3.x: until
2027-06-30). See [SECURITY.md](../SECURITY.md).

## Release process (maintainers)

1. Move *Unreleased* entries in `CHANGELOG.md` under the new version and date.
2. Set `__version__` in `src/keel/__init__.py` (PEP 440, e.g. `4.1.0` or `4.1.0rc1`).
3. Merge to `main`, then tag: `git tag -s v4.1.0 && git push origin v4.1.0`
   (pre-releases: `v4.1.0-rc.1`).
4. The release workflow tests, builds the wheel and sdist, attests them, and publishes the
   GitHub release with `install.sh` and `SHA256SUMS`. Pre-release tags are marked as
   pre-releases.
