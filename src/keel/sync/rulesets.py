"""Branch rulesets and merge settings derived from ``.keel/config.yml``."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from keel.config import Config
from keel.sync.github import Client, GitHubError
from keel.sync.workflow import VERIFY_JOB

RULESET_NAME = "keel"
RULESET_PATH = Path(".keel/ruleset.json")
GITHUB_ACTIONS_APP_ID = 15368  # only GitHub Actions may report the `verify` check

PERMISSION_HINT = """\
keel could not change the rulesets of {repo} (HTTP {status}: {detail}).
What is missing:
  - a token with admin rights on the repository: `gh auth login` with the `repo` scope, or a
    fine-grained token with "Administration: Read and write";
  - for private repositories, rulesets need GitHub Pro, Team or Enterprise.
How to fix it: ask a repository admin to run `keel sync --github`, or to import
{path} under Settings → Rules → Rulesets → New ruleset → Import a ruleset."""


def ruleset(config: Config) -> dict[str, Any]:
    policy = config.merge
    rules: list[dict[str, Any]] = [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {
            "type": "pull_request",
            "parameters": {
                "required_approving_review_count": policy.required_approvals,
                "dismiss_stale_reviews_on_push": policy.dismiss_stale_reviews,
                "require_code_owner_review": policy.require_code_owner_review,
                "require_last_push_approval": False,
                "required_review_thread_resolution": True,
                "allowed_merge_methods": list(policy.methods),
            },
        },
        {
            "type": "required_status_checks",
            "parameters": {
                "strict_required_status_checks_policy": False,
                "required_status_checks": [
                    {"context": check, "integration_id": GITHUB_ACTIONS_APP_ID}
                    for check in dict.fromkeys((VERIFY_JOB, *policy.required_checks))
                ],
            },
        },
    ]
    if policy.linear_history:
        rules.insert(2, {"type": "required_linear_history"})
    return {
        "name": RULESET_NAME,
        "target": "branch",
        "enforcement": "active",
        "conditions": {
            "ref_name": {"include": [f"refs/heads/{b}" for b in config.branches], "exclude": []}
        },
        # Repository admins may merge a pull request without the checks (never push directly).
        "bypass_actors": (
            [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}]
            if policy.admin_bypass
            else []
        ),
        "rules": rules,
    }


def repo_settings(config: Config) -> dict[str, Any]:
    methods = set(config.merge.methods)
    settings: dict[str, Any] = {
        "allow_squash_merge": "squash" in methods,
        "allow_merge_commit": "merge" in methods,
        "allow_rebase_merge": "rebase" in methods,
        "delete_branch_on_merge": True,
    }
    if "squash" in methods:
        settings["squash_merge_commit_title"] = "PR_TITLE"
        settings["squash_merge_commit_message"] = "PR_BODY"
    return settings


def render(config: Config) -> str:
    return json.dumps(ruleset(config), indent=2) + "\n"


@dataclass
class ApplyReport:
    lines: list[str] = field(default_factory=list)
    degraded: bool = False


def apply(client: Client, repo: str, config: Config) -> ApplyReport:
    report = ApplyReport()
    try:
        client.request("PATCH", f"/repos/{repo}", repo_settings(config))
        report.lines.append(
            f"merge methods: {', '.join(config.merge.methods)} (repository settings updated)"
        )
    except GitHubError as exc:
        report.degraded = True
        report.lines.append(
            f"could not update merge settings (HTTP {exc.status}: {exc.detail}); "  # noqa: S608
            "set them under Settings → General → Pull Requests"
        )
    body = ruleset(config)
    try:
        existing = client.request("GET", f"/repos/{repo}/rulesets?includes_parents=false") or []
        match = next((r for r in existing if r.get("name") == RULESET_NAME), None)
        if match:
            client.request("PUT", f"/repos/{repo}/rulesets/{match['id']}", body)
            report.lines.append(
                f"ruleset '{RULESET_NAME}' updated for {', '.join(config.branches)}"
            )
        else:
            client.request("POST", f"/repos/{repo}/rulesets", body)
            report.lines.append(
                f"ruleset '{RULESET_NAME}' created for {', '.join(config.branches)}"
            )
    except GitHubError as exc:
        if exc.status not in (401, 403, 404, 422):
            raise
        report.degraded = True
        report.lines.append(
            PERMISSION_HINT.format(
                repo=repo, status=exc.status, detail=exc.detail, path=RULESET_PATH
            )
        )
    return report
