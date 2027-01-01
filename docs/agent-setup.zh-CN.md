# 让 coding agent 帮你接入 keel

keel 的设计目标之一，是让 coding agent（Claude Code、Codex、Cursor 等）照着 keel 自己的命令，把一个仓库接入 keel。分工是：keel 提供事实、告诉 agent 下一步做什么、检查做得对不对；agent 写技术方案、挑选检查；你只在关键选择上确认。keel 自己不调用 AI 来做接入。

[English](agent-setup.md)

## 第一段：接入一次

先安装 keel（`uv tool install 'keel-review[ai,openai]'`，或 `curl -fsSL https://raw.githubusercontent.com/neobangllc/keel/main/install.sh | sh`），在 agent 里打开仓库，对它说：

> 用 keel 帮我接入这个仓库。先运行 `keel guide agent`，照着做。

agent 会按下面的步骤做，每做完一步就运行 `keel setup status` 看还剩什么：

| # | 步骤 | agent 运行 | 会问你 |
| --- | --- | --- | --- |
| 1 | 开分支 | `git switch -c chore/keel-setup` | — |
| 2 | 初始化 | `keel init --dry-run`、`keel init` | — |
| 3 | 了解仓库 | `keel inspect` | — |
| 4 | 技术方案 | `keel arch modules --draft`，再按层 `--group`，编辑 `docs/architecture.md`，`keel arch-check` | 分哪些层、哪些依赖方向要定成规则 |
| 5 | 选检查 | `keel action suggest`、`keel action new <名字> --from <示例>`、`keel check --action <名字> --all-files` | 加哪些检查；AI 用哪家 |
| 6 | 老问题进基线 | `keel baseline init` | 现在就失败的检查怎么处理 |
| 7 | 生成 CI 和钩子 | `keel update`（需要时）、`keel sync`（在共用的 worktree 里默认不装钩子） | 共用 worktree 时要不要装 pre-push 钩子；已有 CI 的哪些 job 要纳入必需检查 |
| 8 | AI key | `keel setup status`，之后 `keel ai test` | 请你自己去 GitHub Secrets 里添加 |
| 9 | 开 PR | `keel check`、提交、推送 | 审阅并合并 PR |
| 10 | 分支保护 | `keel sync --github`——**只在你同意后** | 要不要应用 |

agent 不会直接提交到 `main`，不会不问你就运行 `keel sync --github`，也不会读取你的 API key；它只会告诉你该在 GitHub Secrets 里加哪些 key。它照着做的完整手册就是 `keel guide agent` 的输出（[原文](../src/keel/templates/agent-guide.md)）。

用 Claude Code 的话，还可以装一个指向这份手册的小 skill：`keel guide skill --install`（会写入 `.claude/skills/keel/SKILL.md`）。

## 第二段：平时自动发生

- **`git push`**：pre-push 钩子运行 `when` 含 `push` 的 action（这些要快）。
- **PR**：GitHub Actions 运行 `when` 含 `pr` 的全部 action，汇总成一个必需检查 `verify`。老问题已经在基线里，只有新问题会失败。
- **hotfix PR**（`hotfix/…` 分支）：只跑 `when` 含 `hotfix` 的 action；合并后自动开 issue 列出被跳过的检查。
- **写代码时**：你和 agent 先读 `docs/architecture.md` 和已通过的 RFC（`AGENTS.md` / `CLAUDE.md` 里写明了），推送前运行 `keel check`。

## 第三段：改检查

直接跟 agent 说，例如"加一个检查……"或"去掉 semgrep 检查"。它会用这些命令：

```bash
keel action suggest                      # 还有哪些适合，带真实命令
keel action new <名字> --from <示例>      # 从目录里加（或用 --run '<命令>'）
keel action edit <名字> | rm <名字>       # 修改或删除
keel baseline init --action <名字>        # 新加的 action 可以先把老问题记进基线
keel sync                                # 改了 action 或 .keel/config.yml 之后都要跑
keel rfc new '<标题>'                     # 改设计先写 RFC
```

基线只减不增。要给已有的检查接受新的问题，必须用 `keel baseline update --allow-growth --reason '<理由>'`，理由会记进基线文件，在 PR 里可以审阅。

## 给工具作者

这些命令都支持 `--json`，输出格式和退出码见 [JSON 输出](json-output.md)（英文）。
