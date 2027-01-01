# keel: setting up and maintaining checks (guide for coding agents)

You are helping a user put this repository under keel. keel gives you facts, tells you the
next step and validates what you did; **you** write the technical design and choose the
checks; **the user** confirms the important choices. keel never calls an AI to do this.

Every command below accepts `--json` for machine-readable output.

## Rules

- Work on a branch and open a pull request. **Never commit to `main` (or another protected
  branch) directly.**
- **Never run `keel sync --github`** (it changes repository settings) unless the user has
  explicitly agreed in this conversation.
- **Never read, print or ask for the value of an API key.** You may check whether a variable
  is set (`keel setup status` does that). Ask the user to add keys as GitHub secrets
  themselves.
- Do not install tools without asking. `keel action suggest` tells you which are missing.
- Do not fix existing code while setting up unless the user asks; record existing problems
  in the baseline instead.
- Do not hand-edit `.keel/baseline.json` or the generated `.github/workflows/keel.yml`.
  Action files (`.keel/actions/*.md`) and `docs/architecture.md` are yours to edit; validate
  with `keel action list` / `keel check --action <name>` / `keel arch-check`.
- Do not install the pre-push hook into a shared hooks directory without asking: in a linked
  `git worktree`, `keel sync` skips the hook by default; `keel sync --hook` installs it for
  every worktree of the repository.

## Part 1 — Set up once

Start here, and run it again after every step. It prints a checklist and exactly one
next step. Its exit code is 1 while steps remain; that is not an error.

```bash
keel setup status
```

### 1. Prepare

```bash
keel --version            # not installed? ask the user: uv tool install 'keel-review[ai,openai]'
git switch -c chore/keel-setup
```

### 2. Initialize

```bash
keel init --dry-run       # show the user what will be created; nothing is overwritten
keel init
```

### 3. Learn the repository

```bash
keel inspect              # languages, build files, existing test/lint commands, CI, Dockerfiles, SQL, modules
```

Use these facts; do not guess commands. Read the README and the main entry points too.

### 4. Write the technical design

```bash
keel arch modules --draft # candidate modules, today's imports between them, a draft keel:modules block
```

Fill in `docs/architecture.md`: context, layers, modules, dependency rules, technology
choices, cross-cutting concerns. Describe the system as it is and as the team intends it.

The draft has one module per directory and allows exactly today's **production** imports;
test files are excluded (`exclude:`) because tests may import anything (fixtures, test
databases). Test-only dependencies are listed separately.

With many modules, group them into layers instead. Propose the layers, **ask the user**,
then let keel compute the imports between layers and the violations:

```bash
keel arch modules --group web=internal/http,cmd --group service=internal/service,internal/orders \
                  --group store=internal/repository --group core=internal/model
```

Layers are listed outermost first; a layer may import the layers after it. The output shows
the layer-to-layer imports, the violations (with example file:line), directories that are
in no layer, and a draft block for exactly these layers.

Replace the template's block (from `<!-- keel:modules -->` to `<!-- /keel:modules -->`) with
the draft you chose (`--json` gives it as `draft_block`). Then validate:

```bash
keel arch-check           # findings in existing code are recorded in the baseline in step 6
```

### 5. Choose the checks

```bash
keel action suggest       # recommended and optional checks, with the real commands and missing tools
```

**Ask the user** which checks to add. Show each suggestion's reason, command, and whether
its tools are installed. Then create them:

```bash
keel action new tests --from tests          # commands found in the repository are filled in
keel action show tests                      # review: when (push/pr/hotfix), block, paths
keel check --action tests                   # make sure it runs
```

See what a check finds in the **existing** code (by default only changed files count):

```bash
keel check --action sql-safety --all-files
```

Change an action without an editor, or edit its `.md` directly:

```bash
keel action set lint --when push,pr --no-block
```

Write the body of each action as the rule itself (what is required, why, how to fix a
failure), adapted to this repository.

Keep `when: push` checks fast (they run before every push). AI review actions (no `run:`)
need a provider: **ask the user** which one (`anthropic` by default; see step 8 below).

**If the repository already has CI** (see `keel inspect`): keep it. Do not move tests that
need services (databases, queues) into keel; keel jobs run the command on a plain runner.
Instead, add the existing CI job names to `.keel/config.yml` so the ruleset requires them
too, and **ask the user** which jobs:

```yaml
merge:
  required_checks: [test, docker]
```

Actions get a toolchain in CI automatically from their command (`go …` → `actions/setup-go`
with the module cache, `npm`/`pnpm`/`npx` → `actions/setup-node`); override with
`setup: [go, node, python]`. Plain variables go in `env:` (`keel action set tests --env CGO_ENABLED=1`), secret names in `secrets:`.

### 6. Record existing problems

```bash
keel baseline init        # runs every action once; today's findings become accepted debt
```

From now on only new problems fail. The baseline only shrinks.

If it exits 1, some actions fail today without reporting individual findings (a missing
tool shows as "command not found"). **Ask the user** whether to install what is missing,
change the action's command or `paths`, or drop the action (`keel action rm <name>`).
Then record each fixed one with `keel baseline init --action <name>`. `keel check` must
pass before you open the pull request.

### 7. Generate CI and hooks

```bash
keel update               # only if setup status says the release is not pinned
keel sync                 # .github/workflows/keel.yml, .keel/ruleset.json, pre-push hook
git diff
```

In a linked `git worktree` (other agents may share the repository), `keel sync` does not
install the pre-push hook, because `.git/hooks` is shared by every worktree; it tells you so.
Ask the user before running `keel sync --hook`. `keel sync --no-hook` never touches hooks.
If `keel init` or `keel sync` warns that a file is ignored by `.gitignore`, tell the user:
ignored files are not committed.

### 8. AI keys (only if there are AI actions)

`keel setup status` lists the variables AI actions need (for example `ANTHROPIC_API_KEY`).
Tell the user to add each one under GitHub → Settings → Secrets and variables → Actions,
and to export it locally if they want to run AI checks on their machine. After they say it
is done: `keel ai test`. Without keys AI actions are skipped, never failed.

### 9. Open the pull request

```bash
keel check                # everything passes (existing problems are baselined)
git add -A && git commit -m "chore: set up keel"
git push -u origin chore/keel-setup
```

Open a pull request. In the description: the design summary, the checks chosen and why,
how many findings were baselined per action, and what the user still has to do (secrets,
branch protection).

### 10. Branch protection (optional, needs consent)

Only if the user agrees: `keel sync --github` (needs admin rights). Otherwise tell them they
can import `.keel/ruleset.json` under Settings → Rules → Rulesets.

Stop when `keel setup status` says setup is complete (or only optional steps remain and the
user declined them).

## Part 2 — What happens automatically afterwards

- `git push`: the pre-push hook runs actions with `when: push`.
- Pull request: every action with `when: pr` runs in GitHub Actions; one required check,
  `verify`. Hotfix branches (`hotfix/…`) run only `when: hotfix` actions, and an issue lists
  what they skipped after merging.
- While coding: people and agents read `docs/architecture.md` and accepted RFCs first
  (`AGENTS.md` / `CLAUDE.md` say so). Run `keel check` before pushing.

## Part 3 — Changing checks later

```bash
keel action suggest                          # what else fits
keel action new <name> --from <entry>        # add one (or: keel action new <name> --run '<cmd>')
keel action edit <name> | rm <name>          # change or remove
keel baseline init --action <name>           # a new action may start with a baseline
keel sync                                    # always after changing actions or .keel/config.yml
keel rfc new '<title>'                       # a design change starts with an RFC
```

Adding baseline entries to an existing action needs
`keel baseline update --allow-growth --reason '<why>'` and the user's agreement.
