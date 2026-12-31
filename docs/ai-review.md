# AI review

An action without `run:` is reviewed by an AI model. The action's body is the rule.

```markdown
---
title: 数据访问走 repository 层
when: [pr]
paths: ["src/**"]
---

Handlers and services never run SQL or use the database driver directly; they call a
repository in `src/repositories/`. New queries get a repository method with a test.
```

## What the model sees

- **System prompt** (the same for every AI action in a run, so it is cached): review
  instructions, the action document, `docs/architecture.md` and every RFC with
  `status: accepted`.
- **Message**: the diff of the change, limited to files matching the action's `paths`, plus
  the list of changed files. Locally, uncommitted and untracked files are included.

Nothing else from the repository is sent. Budgets keep the cost predictable:
`ai.max_diff_chars` (default 60 000 characters) and `ai.max_doc_chars` (40 000). When
something is cut, the result says so ("diff truncated to … characters") and the model is
told to judge only what it saw.

## The answer

The model answers with JSON matching a schema (structured outputs): `verdict`
(`pass`/`fail`), a one-sentence `summary`, and `findings` with `path`, `line`, `severity`
(`error`/`warning`) and `message`. Findings show up as annotations on the pull request.
The summary and findings are written in the language of the action document.

## Blocking

AI actions **do not block by default** (`block: false`): failures are warnings. Set
`block: true` in the frontmatter once the rule has proven reliable.

## Keys and providers

- The key comes from the environment variable `ai.api_key_env` (default
  `ANTHROPIC_API_KEY`); in CI add it as a repository secret. **Without a key, AI actions
  report "skipped (AI key not configured)" and never fail.**
- Default provider: Anthropic, through the official `anthropic` Python SDK
  (`pip install 'keel-review[ai]'`; the GitHub Action always includes it). Default model:
  `claude-sonnet-5-5`, configurable with `ai.model`. The request uses prompt caching for
  the system prompt and, on models that support it, server-side refusal fallbacks.
- Other providers implement `keel.ai.provider.Provider` (`review(request) -> response`) and
  are registered in `keel.ai.provider.get_provider`.

Errors from the provider (network, rate limits after retries, refusals) make the action
**error**, which only blocks if the action has `block: true`.
