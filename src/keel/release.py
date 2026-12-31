"""Find keel releases and the commit SHAs behind their tags."""

from __future__ import annotations

import re
import subprocess

from keel.errors import KeelError

_TAG = re.compile(
    r"^(?P<sha>[0-9a-f]{40})\trefs/tags/v(?P<ver>\d+\.\d+\.\d+(?:-?[0-9A-Za-z.]+)?)(?P<peeled>\^\{\})?$"
)


def _ls_remote(source: str) -> str:
    url = f"https://github.com/{source}.git"
    try:
        proc = subprocess.run(
            ["git", "ls-remote", "--tags", url], capture_output=True, text=True, timeout=60
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise KeelError(f"cannot list tags of {url}: {exc}") from exc
    if proc.returncode != 0:
        raise KeelError(f"cannot list tags of {url}: {proc.stderr.strip()}")
    return proc.stdout


def tags(source: str, listing: str | None = None) -> dict[str, str]:
    """``{version: commit sha}``; annotated tags resolve to the commit they point at."""
    text = _ls_remote(source) if listing is None else listing
    out: dict[str, str] = {}
    peeled: dict[str, str] = {}
    for line in text.splitlines():
        m = _TAG.match(line.strip())
        if not m:
            continue
        (peeled if m.group("peeled") else out)[m.group("ver")] = m.group("sha")
    out.update(peeled)
    return out


def _key(version: str) -> tuple[int, int, int, int, str]:
    m = re.match(r"(\d+)\.(\d+)\.(\d+)(.*)", version)
    if not m:
        return (0, 0, 0, 0, version)
    pre = m.group(4)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, pre)


def latest(versions: dict[str, str], *, prerelease: bool = False) -> str | None:
    candidates = [
        v for v in versions if prerelease or not re.search(r"\d-|[a-z]", v.split(".", 2)[-1])
    ]
    return max(candidates, key=_key) if candidates else None


def resolve(source: str, version: str | None, *, listing: str | None = None) -> tuple[str, str]:
    """Return ``(version, sha)`` for ``version`` (default: the latest stable release)."""
    found = tags(source, listing)
    if version is None:
        version = latest(found)
        if version is None:
            raise KeelError(f"no releases found in {source}")
    version = version.removeprefix("v")
    if version not in found:
        raise KeelError(f"{source} has no tag v{version}")
    return version, found[version]
