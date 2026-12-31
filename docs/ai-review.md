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

- **System prompt** (the same for every AI action in a run; cached on the official Anthropic endpoint): review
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

## Providers

Choose the provider under `ai:` in `.keel/config.yml`; every AI action uses it unless the
action overrides it. Without any `ai:` settings keel uses Anthropic, `claude-sonnet-5-5`
and the `ANTHROPIC_API_KEY` secret — a keel 4.0 configuration keeps working unchanged.

```yaml
ai:
  provider: deepseek            # a preset name from the table below
  model: deepseek-chat          # required for every provider except anthropic
  api_key_env: DEEPSEEK_API_KEY # optional: defaults to the preset's variable; '' = no key
  base_url: https://...         # optional: defaults to the preset's endpoint
```

keel speaks two API formats: **Anthropic Messages** (official `anthropic` SDK) and
**OpenAI Chat Completions** (official `openai` SDK). A preset fills in the format, the
endpoint and the key variable from the provider's documentation:

| `provider` | API format | Default `base_url` | Default key variable (GitHub secret) | Install | Docs |
| --- | --- | --- | --- | --- | --- |
| `anthropic` (default) | Anthropic | official | `ANTHROPIC_API_KEY` | `keel-review[ai]` | [docs](https://platform.claude.com/docs/en/api/overview) |
| `openai` | OpenAI | official | `OPENAI_API_KEY` | `keel-review[openai]` | [docs](https://developers.openai.com/api/reference/resources/chat) |
| `gemini` | OpenAI | `https://generativelanguage.googleapis.com/v1beta/openai/` | `GEMINI_API_KEY` | `keel-review[openai]` | [docs](https://ai.google.dev/gemini-api/docs/openai) |
| `deepseek` | OpenAI | `https://api.deepseek.com` | `DEEPSEEK_API_KEY` | `keel-review[openai]` | [docs](https://api-docs.deepseek.com/) |
| `qwen` | OpenAI | `https://dashscope.aliyuncs.com/compatible-mode/v1` (Beijing) | `DASHSCOPE_API_KEY` | `keel-review[openai]` | [docs](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope) |
| `kimi` | OpenAI | `https://api.moonshot.cn/v1` | `MOONSHOT_API_KEY` | `keel-review[openai]` | [docs](https://platform.moonshot.cn/docs/guide/start-using-kimi-api) |
| `zhipu` | OpenAI | `https://open.bigmodel.cn/api/paas/v4/` | `ZAI_API_KEY` | `keel-review[openai]` | [docs](https://docs.bigmodel.cn/cn/guide/develop/openai/introduction) |
| `openrouter` | OpenAI | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `keel-review[openai]` | [docs](https://openrouter.ai/docs/quickstart) |
| `ollama` | OpenAI | `http://localhost:11434/v1/` | none | `keel-review[openai]` | [docs](https://docs.ollama.com/api/openai-compatibility) |
| `openai-compatible` | OpenAI | **required** | **required** (`''` for none) | `keel-review[openai]` | |
| `anthropic-compatible` | Anthropic | **required** | **required** (`''` for none) | `keel-review[ai]` | |

- Only `anthropic` has a default model; for every other provider set `ai.model` (keel stops
  with an example if it is missing). Model names change often, so keel does not guess them.
- Other regions: set `base_url`, e.g. Qwen Singapore
  `https://dashscope-intl.aliyuncs.com/compatible-mode/v1` or Kimi international
  `https://api.moonshot.ai/v1` (see the linked docs).
- Install: `uv tool install 'keel-review[ai,openai]'`. The GitHub Action always includes
  both SDKs.
- Prompt caching and server-side refusal fallbacks are Anthropic features; keel sends them
  only to the official Anthropic endpoint, never when `base_url` is set or for compatible
  endpoints.
- Structured output: Anthropic uses JSON-schema output. For OpenAI-format endpoints keel
  asks for `response_format: json_schema`, falls back to `json_object` and then to plain text
  when the endpoint rejects it, and always validates the answer. An answer that is not valid
  review JSON makes the action **error**; it is never treated as a pass.

### Keys in GitHub Actions

Add the key as a repository secret under Settings → Secrets and variables → Actions → New
repository secret, named exactly like the key variable (`DEEPSEEK_API_KEY`, ...).
`keel sync` gives each AI job only the secret its provider needs (none for `ollama` or
`api_key_env: ''`); `base_url` is read from the config. **Without the secret, AI actions
report "skipped (AI key not configured)" and never fail.** Locally, export the variable.

### Check the setup: `keel ai test`

```bash
export DEEPSEEK_API_KEY=...
keel ai test                    # the global ai: settings
keel ai test --action layering  # an action's own ai: override
```

It sends one tiny request and prints the provider, endpoint, model, whether the key is set,
and the tokens used; exit code 1 when it does not work.

### Examples

Switch to DeepSeek:

```yaml
# .keel/config.yml
ai:
  provider: deepseek
  model: deepseek-chat
```

and add the `DEEPSEEK_API_KEY` secret, then run `keel sync`.

Use a local Ollama model (no key; for local runs or self-hosted runners that can reach it):

```yaml
ai:
  provider: ollama
  model: qwen3
  # base_url: http://gpu-box.internal:11434/v1/   # if Ollama runs elsewhere
```

One action uses a different model:

```markdown
---
title: Security review
ai:
  provider: openrouter
  model: <a strong model from openrouter.ai/models>
---

Review the change for injection, authorization and secret-handling problems.
```

Fields in an action's `ai:` replace the global ones. If it names another `provider`, the
global model, key variable and endpoint are not inherited. Only actions without `run:` may
have `ai:`.

### Other providers

Anything that speaks one of the two formats works through `openai-compatible` or
`anthropic-compatible`:

```yaml
ai:
  provider: openai-compatible
  base_url: https://llm.example.com/v1
  model: my-model
  api_key_env: MY_LLM_API_KEY      # or '' when the endpoint needs no key
```

To add a new API format, implement `keel.ai.provider.Provider` (`review(request) ->
response`) and register it in `keel.ai.provider.get_provider`.

Errors from the provider (network, rate limits after retries, refusals) make the action
**error**, which only blocks if the action has `block: true`.
