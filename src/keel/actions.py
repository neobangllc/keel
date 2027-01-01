"""Action documents: ``.keel/actions/<name>.md``.

One file is one check. The file name is the action name. The YAML frontmatter says when
the check runs and whether a failure blocks; the Markdown body explains the rule to
people and, for actions without ``run:``, is the instruction the AI reviewer follows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from keel import frontmatter
from keel.config import AI_FIELDS, AIOverride, check_keys, parse_ai_fields
from keel.errors import ConfigError

ACTIONS_DIR = Path(".keel/actions")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")
FIELDS = {
    "title",
    "when",
    "block",
    "paths",
    "branches",
    "skip_labels",
    "timeout",
    "run",
    "dir",
    "ai",
    "env",
    "secrets",
    "setup",
}
DEFAULT_TIMEOUT = 10
SETUPS = ("go", "node", "python")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_GO = re.compile(r"(^|[\s;&|(])(go|gofmt|golangci-lint|staticcheck|govulncheck)\s")
_NODE = re.compile(r"(^|[\s;&|(])(npm|npx|pnpm|yarn|node|bun|tsc|eslint|prettier|vitest|jest)\s")


def infer_setup(run: str | None) -> tuple[str, ...]:
    """Toolchains a command needs on a GitHub runner, guessed from the words it runs."""
    if not run:
        return ()
    text = f" {run} "
    found = []
    if _GO.search(text):
        found.append("go")
    if _NODE.search(text):
        found.append("node")
    return tuple(found)


class Stage(StrEnum):
    PUSH = "push"
    PR = "pr"
    HOTFIX = "hotfix"


@dataclass(frozen=True)
class Action:
    name: str
    title: str
    when: tuple[Stage, ...]
    block: bool
    paths: tuple[str, ...]
    branches: tuple[str, ...]
    skip_labels: tuple[str, ...]
    timeout: int
    run: str | None
    dir: str | None
    body: str
    path: Path
    ai: AIOverride | None = None
    env: tuple[tuple[str, str], ...] = ()  # plain (non-secret) environment variables
    secrets: tuple[str, ...] = ()  # names of GitHub secrets exposed as environment variables
    setup: tuple[str, ...] = ()  # toolchains the generated job prepares: go, node, python

    @property
    def kind(self) -> str:
        return "command" if self.run else "ai"


def validate_name(name: str) -> str:
    if not NAME_RE.match(name):
        raise ConfigError(
            f"invalid action name {name!r}: use letters, digits and '-' "
            "(start with a letter or digit, at most 64 characters)"
        )
    return name


def _list(data: dict[str, Any], key: str, where: str) -> tuple[str, ...]:
    value = data.get(key)
    if value is None:
        return ()
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError(f"{where}: '{key}' must be a list of non-empty strings")
    return tuple(v.strip() for v in value)


def parse(name: str, text: str, path: Path) -> Action:
    where = str(path)
    validate_name(name)
    data, body = frontmatter.split(text, where)
    check_keys(data, FIELDS, where)

    title = data.get("title", name)
    if not isinstance(title, str) or not title.strip():
        raise ConfigError(f"{where}: 'title' must be a non-empty string")

    raw_when = _list(data, "when", where) or (Stage.PR.value,)
    when: list[Stage] = []
    for item in raw_when:
        try:
            stage = Stage(item)
        except ValueError:
            raise ConfigError(
                f"{where}: 'when' values must be push, pr or hotfix (got {item!r})"
            ) from None
        if stage not in when:
            when.append(stage)

    run = data.get("run")
    if run is not None and (not isinstance(run, str) or not run.strip()):
        raise ConfigError(f"{where}: 'run' must be a non-empty command string")

    block = data.get("block", run is not None)
    if not isinstance(block, bool):
        raise ConfigError(f"{where}: 'block' must be true or false")

    timeout = data.get("timeout", DEFAULT_TIMEOUT)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 360:
        raise ConfigError(f"{where}: 'timeout' must be a number of minutes between 1 and 360")

    workdir = data.get("dir")
    if workdir is not None:
        if not isinstance(workdir, str) or not workdir.strip():
            raise ConfigError(f"{where}: 'dir' must be a relative directory")
        if Path(workdir).is_absolute() or ".." in Path(workdir).parts:
            raise ConfigError(f"{where}: 'dir' must stay inside the repository")
    if run is None and workdir is not None:
        raise ConfigError(f"{where}: 'dir' only applies to actions with 'run'")

    env: list[tuple[str, str]] = []
    raw_env = data.get("env")
    if raw_env is not None:
        if not isinstance(raw_env, dict):
            raise ConfigError(f"{where}: 'env' must be a mapping of NAME: value")
        for key, value in raw_env.items():
            if not isinstance(key, str) or not _ENV_NAME.match(key):
                raise ConfigError(
                    f"{where}: env name {key!r} is not a valid environment variable name"
                )
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ConfigError(
                    f"{where}: env.{key} must be a string or number (put secrets under 'secrets')"
                )
            env.append((key, str(value)))
    secrets = _list(data, "secrets", where)
    for secret in secrets:
        if not _ENV_NAME.match(secret):
            raise ConfigError(
                f"{where}: secret name {secret!r} is not a valid environment variable name"
            )
    if "setup" in data:
        setup = _list(data, "setup", where)
        bad = [s for s in setup if s not in SETUPS]
        if bad:
            raise ConfigError(
                f"{where}: 'setup' values must be {', '.join(SETUPS)} (got {', '.join(bad)})"
            )
    else:
        setup = infer_setup(run if isinstance(run, str) else None)
    if run is None and (env or secrets or "setup" in data):
        raise ConfigError(f"{where}: 'env', 'secrets' and 'setup' only apply to actions with 'run'")

    ai_override: AIOverride | None = None
    if "ai" in data:
        if run is not None:
            raise ConfigError(
                f"{where}: 'ai' only applies to actions without 'run' (AI review actions)"
            )
        raw_ai = data["ai"]
        if not isinstance(raw_ai, dict) or not raw_ai:
            raise ConfigError(
                f"{where}: 'ai' must be a mapping of provider, model, api_key_env, base_url"
            )
        check_keys(raw_ai, AI_FIELDS, f"{where}: ai")
        ai_override = AIOverride(**parse_ai_fields(raw_ai, f"{where}: ai"))

    if run is None and not body.strip():
        raise ConfigError(
            f"{where}: an action without 'run' is reviewed by AI against its body; write the rule in the body"
        )

    return Action(
        name=name,
        title=title.strip(),
        when=tuple(when),
        block=block,
        paths=_list(data, "paths", where),
        branches=_list(data, "branches", where),
        skip_labels=_list(data, "skip_labels", where),
        timeout=timeout,
        run=run.strip() if run else None,
        dir=workdir.strip() if workdir else None,
        body=body,
        path=path,
        ai=ai_override,
        env=tuple(env),
        secrets=secrets,
        setup=tuple(dict.fromkeys(setup)),
    )


def action_path(root: Path, name: str) -> Path:
    return root / ACTIONS_DIR / f"{validate_name(name)}.md"


def load_all(root: Path) -> list[Action]:
    directory = root / ACTIONS_DIR
    if not directory.is_dir():
        return []
    actions: list[Action] = []
    seen: dict[str, Path] = {}
    for file in sorted(directory.glob("*.md")):
        if file.name.lower() == "readme.md":
            continue
        name = file.stem
        rel = file.relative_to(root)
        folded = name.lower()
        if folded in seen:
            raise ConfigError(
                f"{rel}: action name clashes with {seen[folded]} (names are case-insensitive)"
            )
        seen[folded] = rel
        actions.append(parse(name, file.read_text(encoding="utf-8"), rel))
    return actions


def load_one(root: Path, name: str) -> Action:
    path = action_path(root, name)
    if not path.is_file():
        known = ", ".join(a.name for a in load_all(root)) or "none"
        raise ConfigError(f"no action named {name!r} (known: {known})")
    return parse(name, path.read_text(encoding="utf-8"), path.relative_to(root))
