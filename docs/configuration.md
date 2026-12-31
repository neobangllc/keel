# Configuration: `.keel/config.yml`

Repository-wide settings. The checks themselves are [action documents](actions.md); this
file stays small on purpose. Every key is optional.

```yaml
version: 4
branches: [dev, main]
hotfix_prefix: hotfix/
merge:
  methods: [squash, merge]
  linear_history: false
  required_approvals: 1
  dismiss_stale_reviews: true
  require_code_owner_review: false
  admin_bypass: true
  required_checks: [ci]
ai:
  provider: anthropic
  model: claude-sonnet-5-5
  api_key_env: ANTHROPIC_API_KEY
  base_url: https://api.anthropic.com
  max_diff_chars: 60000
  max_doc_chars: 40000
  max_output_tokens: 4000
keel:
  version: 4.0.0
  sha: 0123456789abcdef0123456789abcdef01234567
  pin: sha
  source: neobangllc/keel
format_hook: off
runs_on: ubuntu-latest
```

| Key | Default | Meaning |
| --- | --- | --- |
| `version` | `4` | Format version. |
| `branches` | `[main]` | Target branches: pull requests into them run the `pr`/`hotfix` stages, pushes to them run `push`, and the ruleset protects them. Several are allowed (`[dev, main]`). The first is the default target for local `keel check`. |
| `hotfix_prefix` | `hotfix/` | Pull requests from branches with this prefix run the `hotfix` stage. |
| `merge.methods` | `[squash]` | Allowed merge methods: any of `squash`, `merge`, `rebase`. |
| `merge.linear_history` | `false` | Require linear history (cannot be combined with `merge`). |
| `merge.required_approvals` | `1` | Approving reviews required (0–10). |
| `merge.dismiss_stale_reviews` | `true` | New pushes dismiss approvals. |
| `merge.require_code_owner_review` | `false` | Require a CODEOWNERS review. |
| `merge.admin_bypass` | `true` | Repository admins may merge a pull request without the checks (never push directly). |
| `merge.required_checks` | `[]` | Status checks required besides keel's `verify` (for other workflows). |
| `ai.provider` | `anthropic` | AI provider preset for actions without `run:`: `anthropic`, `openai`, `gemini`, `deepseek`, `qwen`, `kimi`, `zhipu`, `openrouter`, `ollama`, `openai-compatible`, `anthropic-compatible` ([table](ai-review.md#providers)). |
| `ai.model` | `claude-sonnet-5-5` for `anthropic`; required otherwise | Model name passed to the provider. |
| `ai.api_key_env` | the preset's variable (e.g. `ANTHROPIC_API_KEY`) | Environment variable (a GitHub Actions secret in CI) holding the key; `''` when the endpoint needs no key. Without the key AI actions are skipped. |
| `ai.base_url` | the preset's endpoint | API endpoint, for other regions, gateways or self-hosted servers. Setting it on `anthropic` turns off Anthropic-only features (prompt caching, server-side fallbacks). |
| `ai.max_diff_chars` | `60000` | The diff sent to the model is cut at this size; the cut is reported. |
| `ai.max_doc_chars` | `40000` | Budget for `docs/architecture.md` plus accepted RFCs. |
| `ai.max_output_tokens` | `4000` | Maximum length of the model's answer. |
| `keel.version` | the installed release | keel release used by the generated workflow. |
| `keel.sha` | resolved by `keel init` / `keel update` | Commit SHA of that release's tag. |
| `keel.pin` | `sha` | `sha` (`uses: neobangllc/keel@<sha> # v4.0.0`), `tag` (`@v4.0.0`), or `local` (`uses: ./`, for the keel repository itself). |
| `keel.source` | `neobangllc/keel` | Repository of the keel Action (for forks and mirrors). |
| `format_hook` | `off` | Claude Code formatting hook: `off`, `changed-lines` (only lines changed against `HEAD`, with ruff and prettier) or `file`. |
| `runs_on` | `ubuntu-latest` | Runner label for generated jobs. |

After changing the file, run `keel sync` (and `keel sync --github` for merge settings and
rulesets). An AI action can override `provider`, `model`, `api_key_env` and `base_url` in
its own frontmatter (`ai:`); see [AI review](ai-review.md#providers).
