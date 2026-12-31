"""Repository settings: ``.keel/config.yml``.

Checks themselves live in ``.keel/actions/*.md``; this file only holds the few settings
that apply to the whole repository (target branches, merge policy, hotfix prefix, AI
provider, the keel version pinned in generated workflows).
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from keel import providers
from keel.errors import ConfigError

CONFIG_PATH = Path(".keel/config.yml")
MERGE_METHODS = ("squash", "merge", "rebase")
FORMAT_HOOK_MODES = ("off", "changed-lines", "file")
DEFAULT_MODEL = providers.DEFAULT_MODEL
_SHA = re.compile(r"^[0-9a-f]{40}$")


def _suggest(key: str, allowed: set[str]) -> str:
    close = difflib.get_close_matches(key, sorted(allowed), n=1)
    return f" (did you mean '{close[0]}'?)" if close else ""


def check_keys(data: dict[str, Any], allowed: set[str], where: str) -> None:
    for key in data:
        if key not in allowed:
            raise ConfigError(f"{where}: unknown key '{key}'{_suggest(str(key), allowed)}")


def _str_list(value: Any, where: str) -> list[str]:
    if isinstance(value, str):
        return [value]
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"{where} must be a list of non-empty strings")
    return list(value)


def _bool(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{where} must be true or false")
    return value


def _int(value: Any, where: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ConfigError(f"{where} must be an integer between {lo} and {hi}")
    return value


@dataclass(frozen=True)
class MergePolicy:
    methods: tuple[str, ...] = ("squash",)
    linear_history: bool = False
    required_approvals: int = 1
    dismiss_stale_reviews: bool = True
    require_code_owner_review: bool = False
    admin_bypass: bool = True
    required_checks: tuple[str, ...] = ()  # extra status checks besides `verify`


@dataclass(frozen=True)
class AISettings:
    """``ai:`` as written in ``.keel/config.yml``; ``None`` means "the preset's default"."""

    provider: str = providers.DEFAULT_PROVIDER
    model: str | None = None
    api_key_env: str | None = None
    base_url: str | None = None
    max_diff_chars: int = 60_000
    max_doc_chars: int = 40_000
    max_output_tokens: int = 4_000


@dataclass(frozen=True)
class AIOverride:
    """``ai:`` in an action's frontmatter: replaces the matching global settings."""

    provider: str | None = None
    model: str | None = None
    api_key_env: str | None = None
    base_url: str | None = None


@dataclass(frozen=True)
class ResolvedAI:
    """The provider an AI action actually uses, with every preset default filled in."""

    provider: str
    api: str  # providers.ANTHROPIC or providers.OPENAI
    model: str
    api_key_env: str  # "" = no key needed
    base_url: str | None  # None = the SDK's official endpoint
    extra: str
    max_diff_chars: int
    max_doc_chars: int
    max_output_tokens: int

    @property
    def variable_name(self) -> str:
        """Name of the environment variable that holds the key (never its value)."""
        return self.api_key_env

    @property
    def official_anthropic(self) -> bool:
        """Anthropic-only features (prompt caching, server-side fallbacks) are sent only here."""
        return self.api == providers.ANTHROPIC and self.base_url is None


AI_FIELDS = {"provider", "model", "api_key_env", "base_url"}
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def parse_ai_fields(data: dict[str, Any], where: str) -> dict[str, Any]:
    """Validate provider / model / api_key_env / base_url (shared by config and actions)."""
    out: dict[str, Any] = {}
    if "provider" in data:
        name = data["provider"]
        if not isinstance(name, str) or not providers.known(name):
            known = ", ".join(providers.PRESETS)
            raise ConfigError(
                f"{where}.provider: unknown provider {name!r}{providers.suggest(str(name))} (known: {known})"
            )
        out["provider"] = name
    if "model" in data:
        if not isinstance(data["model"], str) or not data["model"].strip():
            raise ConfigError(f"{where}.model must be a non-empty string")
        out["model"] = data["model"].strip()
    if "api_key_env" in data:
        env = data["api_key_env"]
        if env is None:
            env = ""
        if not isinstance(env, str) or (env and not _ENV_NAME.match(env)):
            raise ConfigError(
                f"{where}.api_key_env must be an environment variable name, or '' when no key is needed"
            )
        out["api_key_env"] = env
    if "base_url" in data:
        url = data["base_url"]
        if not isinstance(url, str) or not re.match(r"^https?://\S+$", url):
            raise ConfigError(f"{where}.base_url must be an http(s) URL")
        out["base_url"] = url
    return out


def resolve_ai(
    settings: AISettings, override: AIOverride | None = None, *, where: str = "ai"
) -> ResolvedAI:
    """Fill in preset defaults. Raises ConfigError with an example when something is missing."""
    provider, model, key_env, base_url = (
        settings.provider,
        settings.model,
        settings.api_key_env,
        settings.base_url,
    )
    if override is not None:
        if override.provider is not None and override.provider != provider:
            # Another provider: the global model, key and endpoint belong to the old one.
            provider, model, key_env, base_url = override.provider, None, None, None
        model = override.model if override.model is not None else model
        key_env = override.api_key_env if override.api_key_env is not None else key_env
        base_url = override.base_url if override.base_url is not None else base_url
    preset = providers.PRESETS[provider]
    model = model or preset.default_model
    if not model:
        raise ConfigError(
            f"{where}: provider {provider!r} needs a model; for example\n"
            f"  ai:\n    provider: {provider}\n    model: <a model name from {preset.docs}>"
        )
    if base_url is None:
        if preset.base_url_required:
            raise ConfigError(
                f"{where}: provider {provider!r} needs base_url; for example\n"
                f"  ai:\n    provider: {provider}\n    base_url: https://llm.example.com/v1\n"
                f"    model: {model}\n    api_key_env: MY_LLM_API_KEY"
            )
        base_url = preset.base_url
    if key_env is None:
        key_env = preset.api_key_env
    if key_env is None:
        raise ConfigError(
            f"{where}: provider {provider!r} needs api_key_env (the environment variable / GitHub "
            "secret holding the key), or api_key_env: '' when the endpoint needs no key"
        )
    return ResolvedAI(
        provider=provider,
        api=preset.api,
        model=model,
        api_key_env=key_env,
        base_url=base_url,
        extra=preset.extra,
        max_diff_chars=settings.max_diff_chars,
        max_doc_chars=settings.max_doc_chars,
        max_output_tokens=settings.max_output_tokens,
    )


@dataclass(frozen=True)
class KeelPin:
    """The keel release pinned in the generated workflow."""

    version: str | None = None
    sha: str | None = None
    pin: str = "sha"  # sha | tag
    source: str = "neobangllc/keel"


@dataclass(frozen=True)
class Config:
    branches: tuple[str, ...] = ("main",)
    hotfix_prefix: str = "hotfix/"
    merge: MergePolicy = field(default_factory=MergePolicy)
    ai: AISettings = field(default_factory=AISettings)
    keel: KeelPin = field(default_factory=KeelPin)
    format_hook: str = "off"
    runs_on: str = "ubuntu-latest"

    @property
    def default_branch(self) -> str:
        return self.branches[0]


def parse(data: dict[str, Any], where: str = str(CONFIG_PATH)) -> Config:
    check_keys(
        data,
        {"version", "branches", "hotfix_prefix", "merge", "ai", "keel", "format_hook", "runs_on"},
        where,
    )
    version = data.get("version", 4)
    if version != 4:
        raise ConfigError(f"{where}: 'version' must be 4 (got {version!r})")
    kwargs: dict[str, Any] = {}
    if "branches" in data:
        branches = _str_list(data["branches"], f"{where}: 'branches'")
        if not branches:
            raise ConfigError(f"{where}: 'branches' needs at least one branch")
        if len(set(branches)) != len(branches):
            raise ConfigError(f"{where}: 'branches' has duplicates")
        kwargs["branches"] = tuple(branches)
    if "hotfix_prefix" in data:
        prefix = data["hotfix_prefix"]
        if not isinstance(prefix, str) or not prefix.strip():
            raise ConfigError(f"{where}: 'hotfix_prefix' must be a non-empty string")
        kwargs["hotfix_prefix"] = prefix
    if "merge" in data:
        kwargs["merge"] = _parse_merge(data["merge"], f"{where}: merge")
    if "ai" in data:
        kwargs["ai"] = _parse_ai(data["ai"], f"{where}: ai")
    if "keel" in data:
        kwargs["keel"] = _parse_pin(data["keel"], f"{where}: keel")
    if "format_hook" in data:
        mode = data["format_hook"]
        if mode is False:
            mode = "off"
        if mode not in FORMAT_HOOK_MODES:
            raise ConfigError(
                f"{where}: 'format_hook' must be one of {', '.join(FORMAT_HOOK_MODES)}"
            )
        kwargs["format_hook"] = mode
    if "runs_on" in data:
        if not isinstance(data["runs_on"], str) or not data["runs_on"]:
            raise ConfigError(f"{where}: 'runs_on' must be a runner label")
        kwargs["runs_on"] = data["runs_on"]
    return Config(**kwargs)


def _mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a mapping")
    return value


def _parse_merge(value: Any, where: str) -> MergePolicy:
    data = _mapping(value, where)
    check_keys(
        data,
        {
            "methods",
            "linear_history",
            "required_approvals",
            "dismiss_stale_reviews",
            "require_code_owner_review",
            "admin_bypass",
            "required_checks",
        },
        where,
    )
    kwargs: dict[str, Any] = {}
    if "methods" in data:
        methods = _str_list(data["methods"], f"{where}.methods")
        bad = [m for m in methods if m not in MERGE_METHODS]
        if bad or not methods:
            raise ConfigError(
                f"{where}.methods must be a non-empty subset of {', '.join(MERGE_METHODS)}"
            )
        kwargs["methods"] = tuple(dict.fromkeys(methods))
    if "linear_history" in data:
        kwargs["linear_history"] = _bool(data["linear_history"], f"{where}.linear_history")
    if "required_approvals" in data:
        kwargs["required_approvals"] = _int(
            data["required_approvals"], f"{where}.required_approvals", 0, 10
        )
    for key in ("dismiss_stale_reviews", "require_code_owner_review", "admin_bypass"):
        if key in data:
            kwargs[key] = _bool(data[key], f"{where}.{key}")
    if "required_checks" in data:
        kwargs["required_checks"] = tuple(
            _str_list(data["required_checks"], f"{where}.required_checks")
        )
    policy = MergePolicy(**kwargs)
    if policy.linear_history and "merge" in policy.methods:
        raise ConfigError(
            f"{where}: linear_history cannot be combined with the 'merge' method "
            "(merge commits are not linear); drop one of them"
        )
    return policy


def _parse_ai(value: Any, where: str) -> AISettings:
    data = _mapping(value, where)
    check_keys(data, {*AI_FIELDS, "max_diff_chars", "max_doc_chars", "max_output_tokens"}, where)
    kwargs: dict[str, Any] = parse_ai_fields(data, where)
    if "max_diff_chars" in data:
        kwargs["max_diff_chars"] = _int(
            data["max_diff_chars"], f"{where}.max_diff_chars", 1_000, 2_000_000
        )
    if "max_doc_chars" in data:
        kwargs["max_doc_chars"] = _int(
            data["max_doc_chars"], f"{where}.max_doc_chars", 1_000, 2_000_000
        )
    if "max_output_tokens" in data:
        kwargs["max_output_tokens"] = _int(
            data["max_output_tokens"], f"{where}.max_output_tokens", 256, 64_000
        )
    return AISettings(**kwargs)


def _parse_pin(value: Any, where: str) -> KeelPin:
    data = _mapping(value, where)
    check_keys(data, {"version", "sha", "pin", "source"}, where)
    kwargs: dict[str, Any] = {}
    if "version" in data and data["version"] is not None:
        kwargs["version"] = str(data["version"]).removeprefix("v")
    if "sha" in data and data["sha"] is not None:
        sha = str(data["sha"])
        if not _SHA.match(sha):
            raise ConfigError(f"{where}.sha must be a full 40-character commit SHA")
        kwargs["sha"] = sha
    if "pin" in data:
        if data["pin"] not in ("sha", "tag", "local"):
            raise ConfigError(f"{where}.pin must be 'sha', 'tag' or 'local'")
        kwargs["pin"] = data["pin"]
    if "source" in data:
        src = data["source"]
        if not isinstance(src, str) or not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", src):
            raise ConfigError(f"{where}.source must be owner/repo")
        kwargs["source"] = src
    return KeelPin(**kwargs)


def load(root: Path) -> Config:
    path = root / CONFIG_PATH
    if not path.is_file():
        return Config()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{CONFIG_PATH}: invalid YAML: {exc}") from exc
    if data is None:
        return Config()
    if not isinstance(data, dict):
        raise ConfigError(f"{CONFIG_PATH}: must be a YAML mapping")
    return parse(data)
