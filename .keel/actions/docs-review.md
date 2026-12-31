---
title: 用户可见的变更有文档
when: [pr]
block: false
paths: ["src/**", "action.yml", "install.sh"]
---

Review the change as a documentation maintainer of keel.

- A new or changed command, option, frontmatter field, config key or environment variable
  is described in `docs/` (CLI reference `docs/cli.md`, action format `docs/actions.md`,
  configuration `docs/configuration.md`) and, when it matters to a first-time user, in both
  READMEs (`README.md`, `README.zh-CN.md`).
- Behaviour that breaks existing repositories is called out as breaking in `CHANGELOG.md`
  and in `docs/migration.md`.
- Do not report missing docs for internal refactors or tests.
