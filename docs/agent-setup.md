# Let your coding agent set up keel

keel is built so that a coding agent (Claude Code, Codex, Cursor, …) can put a repository
under keel by following keel's own commands. keel provides the facts, tells the agent the
next step and checks the result; the agent writes the technical design and picks the
checks; you confirm the important choices.

[简体中文](agent-setup.zh-CN.md)

## Part 1 — Set up once

Install keel (`uv tool install 'keel-review[ai,openai]'`, or
`curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | sh`), open
the repository in your agent and say:

> Set up keel in this repository. Run `keel guide agent` and follow it.

The agent then works through these steps, running `keel setup status` after each one to see
what is left:

| # | Step | The agent runs | You are asked |
| --- | --- | --- | --- |
| 1 | Branch | `git switch -c chore/keel-setup` | — |
| 2 | Initialize | `keel init --dry-run`, `keel init` | — |
| 3 | Learn the repository | `keel inspect` | — |
| 4 | Technical design | `keel arch modules --draft`, then `--group` per layer, edits `docs/architecture.md`, `keel arch-check` | which layers and dependency directions are rules |
| 5 | Checks | `keel action suggest`, `keel action new <name> --from <entry>`, `keel check --action <name> --all-files` | which checks to add; which AI provider |
| 6 | Existing problems | `keel baseline init` | what to do with checks that fail today |
| 7 | CI and hooks | `keel update` (if needed), `keel sync` (no hook in a shared worktree unless you agree) | whether to install the pre-push hook in a shared worktree; which existing CI jobs to require |
| 8 | AI keys | `keel setup status`, later `keel ai test` | to add the GitHub secrets yourself |
| 9 | Pull request | `keel check`, commit, push | to review and merge the PR |
| 10 | Branch protection | `keel sync --github` — **only with your consent** | whether to apply it |

The agent never commits to `main`, never runs `keel sync --github` without asking, and never
reads your API keys; it tells you which GitHub secrets to add. The full playbook it follows:
`keel guide agent` ([source](../src/keel/templates/agent-guide.md)).

For Claude Code you can also install a small skill that points to the playbook:
`keel guide skill --install` (writes `.claude/skills/keel/SKILL.md`).

## Part 2 — What happens automatically afterwards

- **`git push`** — the pre-push hook runs the actions with `when: push` (keep these fast).
- **Pull request** — GitHub Actions runs every action with `when: pr`; the single required
  check is `verify`. Existing problems are in the baseline, so only new ones fail.
- **Hotfix pull request** (`hotfix/…` branch) — only actions with `when: hotfix` run; after
  merging, an issue lists the checks it skipped.
- **While coding** — you and your agents read `docs/architecture.md` and the accepted RFCs
  first (`AGENTS.md` / `CLAUDE.md` say so) and run `keel check` before pushing.

## Part 3 — Change the checks

Ask your agent, for example "add a check that …" or "drop the semgrep check". It uses:

```bash
keel action suggest                      # what else fits, with real commands
keel action new <name> --from <entry>    # add from the catalog (or --run '<command>')
keel action edit <name> | rm <name>      # change or remove
keel baseline init --action <name>       # a new action may start with a baseline
keel sync                                # always after changing actions or .keel/config.yml
keel rfc new '<title>'                   # a design change starts with an RFC
```

The baseline only shrinks; accepting new findings for an existing check needs
`keel baseline update --allow-growth --reason '<why>'`, which is recorded and reviewed in the
pull request.

## For tool builders

Every command involved prints JSON with `--json`; the schemas and exit codes are in
[JSON output](json-output.md).
