"""After a hotfix pull request merges: open an issue listing the checks it skipped."""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from keel import actions as actions_mod
from keel.actions import Action, Stage
from keel.errors import KeelError
from keel.sync.github import Client

TITLE = "Hotfix follow-up: #{number} {title}"


@dataclass(frozen=True)
class HotfixPR:
    repo: str
    number: int
    title: str
    url: str
    base_sha: str
    merge_sha: str
    branch: str


def pr_from_env(env: Mapping[str, str] | None = None) -> HotfixPR:
    env = os.environ if env is None else env
    path = env.get("GITHUB_EVENT_PATH")
    repo = env.get("GITHUB_REPOSITORY")
    if not path or not repo or not Path(path).is_file():
        raise KeelError("hotfix-report runs in GitHub Actions on a merged pull_request event")
    event: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    pr = event.get("pull_request") or {}
    if not pr.get("merged"):
        raise KeelError("the pull request is not merged; nothing to report")
    return HotfixPR(
        repo=repo,
        number=int(pr["number"]),
        title=str(pr.get("title") or ""),
        url=str(pr.get("html_url") or ""),
        base_sha=str((pr.get("base") or {}).get("sha") or ""),
        merge_sha=str(pr.get("merge_commit_sha") or ""),
        branch=str((pr.get("head") or {}).get("ref") or ""),
    )


def skipped_actions(all_actions: list[Action]) -> list[Action]:
    """Actions a normal pull request runs that the hotfix did not."""
    return [a for a in all_actions if Stage.PR in a.when and Stage.HOTFIX not in a.when]


def _one_line(command: str, limit: int = 60) -> str:
    lines = [line.strip() for line in command.strip().splitlines() if line.strip()]
    first = lines[0] if lines else ""
    short = first if len(first) <= limit else first[: limit - 1] + "…"
    return short + (" …" if len(lines) > 1 and short == first else "")


def body(pr: HotfixPR, skipped: list[Action]) -> str:
    lines = [
        f"Hotfix {pr.url or f'#{pr.number}'} (`{pr.branch}`) was merged with the hotfix checks only.",
        "",
    ]
    if skipped:
        lines += ["These checks run on normal pull requests but were skipped:", ""]
        for a in skipped:
            kind = "AI review" if a.kind == "ai" else f"`{_one_line(a.run or '')}`"
            block = "blocking" if a.block else "non-blocking"
            lines.append(f"- [ ] **{a.name}** — {a.title} ({kind}, {block})")
        lines += [
            "",
            "Run them against the hotfix change:",
            "",
            "```bash",
            f"git fetch origin && keel check --stage pr --base {pr.base_sha or '<base-sha>'}",
            "```",
            "",
        ]
    else:
        lines += ["Every pull-request check also runs for hotfixes; nothing was skipped.", ""]
    lines += [
        "Also:",
        "",
        "- [ ] Does the fix need an RFC or an update to `docs/architecture.md`? (`keel rfc new '<title>'`)",
        "- [ ] Was a test added that would have caught the problem?",
        "",
        "_Opened by keel after the hotfix merged._",
    ]
    return "\n".join(lines) + "\n"


def report(client: Client, root: Path, pr: HotfixPR) -> str:
    skipped = skipped_actions(actions_mod.load_all(root))
    title = TITLE.format(number=pr.number, title=pr.title)[:250]
    existing = client.request("GET", f"/repos/{pr.repo}/issues?state=all&per_page=100") or []
    for issue in existing:
        if issue.get("title") == title and "pull_request" not in issue:
            return f"follow-up issue already exists: {issue.get('html_url')}"
    created = client.request(
        "POST", f"/repos/{pr.repo}/issues", {"title": title, "body": body(pr, skipped)}
    )
    return f"opened {created.get('html_url')} ({len(skipped)} skipped check(s))"
