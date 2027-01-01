<div align="center">

# keel

**Git 仓库的代码审查关卡：一份架构文档、若干 RFC，每个检查一份 Markdown 文件。**

[![CI](https://github.com/neobangllc/keel/actions/workflows/ci.yml/badge.svg)](https://github.com/neobangllc/keel/actions/workflows/ci.yml)
[![keel](https://github.com/neobangllc/keel/actions/workflows/keel.yml/badge.svg)](https://github.com/neobangllc/keel/actions/workflows/keel.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/neobangllc/keel/badge)](https://scorecard.dev/viewer/?uri=github.com/neobangllc/keel)
[![Release](https://img.shields.io/github/v/release/neobangllc/keel?sort=semver&include_prereleases)](https://github.com/neobangllc/keel/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[English](README.md) · 简体中文

</div>

keel 只做一件事：判断一次改动能不能合并（通知和线上检查属于 keel-stack）。它读取仓库里的文档：

- **`docs/architecture.md`**：技术方案，包括分层、模块、依赖方向、技术选型。人和 AI 助手写代码前先读它。
- **`docs/rfc/`**：设计决策。已通过（accepted）的 RFC 是规则，草稿只是提议。
- **`.keel/actions/<名字>.md`**：一个检查一份文件。写了 `run:` 就执行命令；没写，就由 AI 对照这份文件、架构文档和已通过的 RFC 审查本次改动。

没有内置检查、没有 preset、没有隐式规则：仓库检查什么，完全由 action 文件决定。

```markdown
---
title: 单元测试
when: [push, pr, hotfix]   # pre-push 钩子、PR、hotfix PR
block: true
paths: ["src/**"]
run: uv run pytest -q
---

所有测试必须通过，失败会拦住 PR。
```

## 怎么用

### 一、接入一次

最省事的办法：装好 keel，在 coding agent（Claude Code、Codex、Cursor 等）里打开仓库，对它说"用 keel 帮我接入这个仓库。先运行 `keel guide agent`，照着做。"agent 会了解仓库、起草技术方案、推荐检查、把老问题记进基线，最后开一个 PR；你只需要确认依赖规则和要加哪些检查。详见[让 coding agent 帮你接入](docs/agent-setup.zh-CN.md)。

手动做也是同一套命令，`keel setup status` 随时告诉你下一步：

```bash
uv tool install 'keel-review[ai,openai]'
keel setup status                           # 接入清单 + 唯一的下一步
keel init                                   # 架构文档、RFC 模板、.keel/、AGENTS.md/CLAUDE.md 受管区块
keel inspect                                # 语言、已有命令、CI、模块（只读）
keel arch modules --draft                   # 当前的模块和导入关系 → 写 docs/architecture.md
keel action suggest                         # 适合的检查，命令按你仓库里的真实命令填好
keel action new tests --from tests          # 加你想要的
keel baseline init                          # 老问题记进基线，之后只有新问题会失败
keel sync                                   # 生成 .github/workflows/keel.yml、.keel/ruleset.json、pre-push 钩子
```

`keel init` 绝不覆盖已有文件。另见[上手指南](docs/getting-started.md)（英文）。

### 二、平时自动发生

| 时机 | 运行内容 |
| --- | --- |
| 本地写代码 | 人和 AI 助手遵循 `docs/architecture.md` 和已通过的 RFC（`AGENTS.md` / `CLAUDE.md` 里写明） |
| `git push` | `when` 含 `push` 的 action，要快（pre-push 钩子） |
| PR | `when` 含 `pr` 的 action：全部检查和测试，汇总成一个必需检查 `verify` |
| hotfix PR（`hotfix/…` 分支） | 只跑 `when` 含 `hotfix` 的 action；合并后自动开 issue 列出被跳过的检查 |

### 三、改检查

```bash
keel action suggest | catalog               # 适合的 / keel 自带的全部
keel action new <名字> --from <示例>         # 或：keel action new <名字> --run '<命令>'
keel action edit <名字> | rm <名字>
keel baseline init --action <名字>           # 新加的检查可以先把老问题记进基线
keel sync                                   # 每次改了 .keel/ 之后都要跑
keel rfc new '<标题>'                        # 改设计先写 RFC
```

## 特性

- **增量检查**：命令能拿到 `KEEL_STAGE`、`KEEL_BASE_REF`、`KEEL_CHANGED_FILES`、`KEEL_TARGET_BRANCH`、`KEEL_LABELS`、`KEEL_FINDINGS_FILE`。
- **豁免**：每个 action 都支持 `paths`、`branches`（目标分支）和 `skip_labels`（PR 标签）。
- **AI 审查，模型由你选**：默认 Anthropic（`claude-sonnet-5-5`），也可以用 OpenAI、Gemini、DeepSeek、通义千问、Kimi、智谱 GLM、OpenRouter、本地 Ollama，或任何 OpenAI / Anthropic 兼容接口；可以全局设置，也可以单个 action 覆盖。默认只提醒不拦，`block: true` 才拦；没配 key 时显示"跳过"；用 `keel ai test` 自检。只发送 diff 和相关文档，并限制大小。
- **可选的确定性工具**：`keel arch-check`（Go、TS/JS、Python 的模块依赖检查，正确解析相对导入）和 `keel scan`（单行或跨行正则）。
- **只降不升的基线**：命令可输出 findings（JSON），历史问题记在 `.keel/baseline.json`，新问题会失败。
- **适配你的分支模型**：多个受保护分支（`[dev, main]`）、任意合并方式、可选线性历史；没有 Rulesets 权限时说明缺什么、怎么开。
- **供应链**：生成的 workflow 把 keel 和所有第三方 Action 钉到完整 commit SHA；keel 按自身锁文件安装；发布产物带 GitHub artifact attestations。

## AI 提供方

在 `.keel/config.yml` 的 `ai:` 里选提供方。什么都不写时用 Anthropic + `claude-sonnet-5-5` + `ANTHROPIC_API_KEY`，v4.0 的配置不用改。

```yaml
ai:
  provider: deepseek             # 下表中的预设名
  model: deepseek-chat           # 除 anthropic 外都必须写
  api_key_env: DEEPSEEK_API_KEY  # 可选，默认取预设的变量名；'' 表示不需要 key
  base_url: https://...          # 可选，默认取预设的地址
```

keel 只适配两种接口格式：Anthropic Messages（官方 `anthropic` SDK）和 OpenAI Chat Completions（官方 `openai` SDK）。预设会按各家官方文档帮你填好格式、地址和 key 变量名：

| `provider` | 接口格式 | 默认地址 | 默认 key 变量（GitHub Secret 名） | 需要装 |
| --- | --- | --- | --- | --- |
| `anthropic`（默认） | Anthropic | 官方 | `ANTHROPIC_API_KEY` | `keel-review[ai]` |
| `openai` | OpenAI | 官方 | `OPENAI_API_KEY` | `keel-review[openai]` |
| `gemini` | OpenAI | `https://generativelanguage.googleapis.com/v1beta/openai/` | `GEMINI_API_KEY` | `keel-review[openai]` |
| `deepseek` | OpenAI | `https://api.deepseek.com` | `DEEPSEEK_API_KEY` | `keel-review[openai]` |
| `qwen`（阿里云百炼） | OpenAI | `https://dashscope.aliyuncs.com/compatible-mode/v1`（北京） | `DASHSCOPE_API_KEY` | `keel-review[openai]` |
| `kimi`（Moonshot） | OpenAI | `https://api.moonshot.cn/v1` | `MOONSHOT_API_KEY` | `keel-review[openai]` |
| `zhipu`（智谱 GLM） | OpenAI | `https://open.bigmodel.cn/api/paas/v4/` | `ZAI_API_KEY` | `keel-review[openai]` |
| `openrouter` | OpenAI | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` | `keel-review[openai]` |
| `ollama`（本地） | OpenAI | `http://localhost:11434/v1/` | 不需要 | `keel-review[openai]` |
| `openai-compatible` | OpenAI | 必填 | 必填（不需要 key 时写 `''`） | `keel-review[openai]` |
| `anthropic-compatible` | Anthropic | 必填 | 必填（不需要 key 时写 `''`） | `keel-review[ai]` |

- 只有 `anthropic` 有默认模型，其他提供方必须写 `ai.model`；没写时 keel 会报错并给出示例。
- 海外区域用 `base_url` 改地址，例如百炼新加坡 `https://dashscope-intl.aliyuncs.com/compatible-mode/v1`、Kimi 国际站 `https://api.moonshot.ai/v1`。
- 自己安装时：`uv tool install 'keel-review[ai,openai]'`。GitHub Action 两个 SDK 都会装。
- prompt caching 和服务端 fallback 是 Anthropic 专有功能，只发给 Anthropic 官方地址；设了 `base_url` 或用兼容接口时一律不发。

**在 GitHub Secrets 里配 key**：Settings → Secrets and variables → Actions → New repository secret，名字和 key 变量名完全一致（例如 `DEEPSEEK_API_KEY`）。`keel sync` 生成的 workflow 只给每个 AI job 它自己需要的那一个 secret；`base_url` 不是秘密，直接从配置读取。没配 secret 时 AI action 显示"跳过（未配置 key）"，不算失败。配好后在本地导出同名变量，运行 `keel ai test`（或 `keel ai test --action <名字>`）自检：它会真的发一次很小的请求，告诉你 key、地址和模型能不能用，以及花了多少 token。

例 1，换成 DeepSeek：

```yaml
ai:
  provider: deepseek
  model: deepseek-chat
```

再加 `DEEPSEEK_API_KEY` secret，运行 `keel sync`。

例 2，用本地 Ollama（不需要 key；适合本地运行或能访问到它的自托管 runner）：

```yaml
ai:
  provider: ollama
  model: qwen3
  # base_url: http://gpu-box.internal:11434/v1/   # Ollama 不在本机时
```

例 3，单个 action 用别的模型：

```markdown
---
title: 安全审查
ai:
  provider: openrouter
  model: <openrouter.ai/models 上的一个强模型>
---

检查改动里的注入、越权和密钥处理问题。
```

action 里的 `ai:` 字段会覆盖全局设置；如果换了 `provider`，全局的模型、key 变量和地址都不再沿用。只有没写 `run:` 的 action 才能写 `ai:`。详见 [AI 审查文档](docs/ai-review.md#providers)（英文）。

## 安装

```bash
uv tool install keel-review
pipx install keel-review
curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | sh                    # 最新版本
curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | KEEL_VERSION=X.Y.Z sh  # 固定版本
```

`install.sh` 从 GitHub Release 下载 wheel，校验 SHA-256，装了 GitHub CLI 时还会校验来源证明（attestation）。需要 Python 3.11+ 和 `git`。
包发布到 PyPI 之前，请用 `install.sh`，或
`uv tool install "keel-review[ai,openai] @ https://github.com/neobangllc/keel/releases/download/vX.Y.Z/keel_review-X.Y.Z-py3-none-any.whl"`（把 X.Y.Z 换成 [Releases](https://github.com/neobangllc/keel/releases) 里的版本号）。

## 文档

[docs/](docs/README.md)（英文）：[action 文档格式](docs/actions.md) ·
[配置](docs/configuration.md) · [CLI](docs/cli.md) ·
[GitHub 集成](docs/github.md) · [AI 审查](docs/ai-review.md) ·
[架构检查](docs/architecture-check.md) · [findings 与基线](docs/findings.md) ·
[示例](docs/examples/actions/) · [从 v3 迁移](docs/migration.md) ·
[版本与弃用策略](docs/versioning.md)

keel 用 keel 管理自己：见 [.keel/actions](.keel/actions/) 和 [docs/architecture.md](docs/architecture.md)。

## 贡献与安全

[CONTRIBUTING.md](CONTRIBUTING.md) · [行为准则](CODE_OF_CONDUCT.md) ·
[安全策略](SECURITY.md) · [变更日志](CHANGELOG.md)

## 许可证

[MIT](LICENSE)
