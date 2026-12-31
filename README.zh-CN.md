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

## 什么时候跑什么

| 时机 | 运行内容 |
| --- | --- |
| 本地写代码 | 人和 AI 助手遵循 `docs/architecture.md` 和已通过的 RFC（`AGENTS.md` / `CLAUDE.md` 里写明） |
| `git push` | `when` 含 `push` 的 action，要快（pre-push 钩子） |
| PR | `when` 含 `pr` 的 action：全部检查和测试，汇总成一个必需检查 `verify` |
| hotfix PR（`hotfix/…` 分支） | 只跑 `when` 含 `hotfix` 的 action；合并后自动开 issue 列出被跳过的检查 |

## 快速开始

```bash
uv tool install keel-review                 # 或 pipx install keel-review，或下面的 install.sh
keel init                                   # 架构文档、RFC 模板、.keel/、AGENTS.md/CLAUDE.md 受管区块
keel action new tests --run "uv run pytest -q" --when push --when pr
keel action new layering --title "数据访问走 repository 层"      # AI 审查 action
keel check                                  # 本地跑 pr 阶段
keel sync                                   # 生成 .github/workflows/keel.yml、.keel/ruleset.json、pre-push 钩子
keel sync --github                          # 应用分支 Rulesets（需要管理员权限）
```

`keel init` 绝不覆盖已有文件，只在 `AGENTS.md` 和 `CLAUDE.md` 里插入一个带标记的区块。详见[上手指南](docs/getting-started.md)。

## 特性

- **增量检查**：命令能拿到 `KEEL_STAGE`、`KEEL_BASE_REF`、`KEEL_CHANGED_FILES`、`KEEL_TARGET_BRANCH`、`KEEL_LABELS`、`KEEL_FINDINGS_FILE`。
- **豁免**：每个 action 都支持 `paths`、`branches`（目标分支）和 `skip_labels`（PR 标签）。
- **AI 审查**（默认 Anthropic，`claude-sonnet-5-5`，提供方走接口隔离）：默认只提醒不拦，`block: true` 才拦；没配 key 时显示"跳过"。只发送 diff 和相关文档，并限制大小。
- **可选的确定性工具**：`keel arch-check`（Go、TS/JS、Python 的模块依赖检查，正确解析相对导入）和 `keel scan`（单行或跨行正则）。
- **只降不升的基线**：命令可输出 findings（JSON），历史问题记在 `.keel/baseline.json`，新问题会失败。
- **适配你的分支模型**：多个受保护分支（`[dev, main]`）、任意合并方式、可选线性历史；没有 Rulesets 权限时说明缺什么、怎么开。
- **供应链**：生成的 workflow 把 keel 和所有第三方 Action 钉到完整 commit SHA；keel 按自身锁文件安装；发布产物带 GitHub artifact attestations。

## 安装

```bash
uv tool install keel-review
pipx install keel-review
curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | sh                    # 最新版本
curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | KEEL_VERSION=4.0.0 sh  # 固定版本
```

`install.sh` 从 GitHub Release 下载 wheel，校验 SHA-256，装了 GitHub CLI 时还会校验来源证明（attestation）。需要 Python 3.11+ 和 `git`。
包发布到 PyPI 之前，请用 `install.sh`，或
`uv tool install "keel-review[ai] @ https://github.com/neobangllc/keel/releases/download/v4.0.0/keel_review-4.0.0-py3-none-any.whl"`。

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
