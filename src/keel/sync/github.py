"""Minimal GitHub REST client (stdlib only)."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from keel.errors import KeelError

API = "https://api.github.com"


class GitHubError(KeelError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"GitHub API returned HTTP {status}: {message}")
        self.status = status
        self.detail = message


class Client(Protocol):
    def request(self, method: str, path: str, body: Any | None = None) -> Any: ...


def resolve_token(env: dict[str, str] | None = None) -> str | None:
    env = dict(os.environ) if env is None else env
    for key in ("GH_TOKEN", "GITHUB_TOKEN"):
        if env.get(key):
            return env[key]
    gh = shutil.which("gh")
    if gh:
        proc = subprocess.run([gh, "auth", "token"], capture_output=True, text=True)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    return None


@dataclass
class RestClient:
    token: str
    api: str = API

    def request(self, method: str, path: str, body: Any | None = None) -> Any:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(  # noqa: S310 - fixed https API base
            f"{self.api}{path}",
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "keel-cli",
                **({"Content-Type": "application/json"} if data else {}),
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            with contextlib.suppress(ValueError, AttributeError):
                detail = json.loads(detail).get("message", detail)
            raise GitHubError(exc.code, detail) from exc
        except urllib.error.URLError as exc:
            raise KeelError(f"cannot reach the GitHub API: {exc.reason}") from exc
        return json.loads(raw) if raw else None
