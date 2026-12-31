"""AI provider presets: which API format, endpoint and key variable each name stands for.

keel talks to two API formats: Anthropic Messages (the ``anthropic`` SDK) and OpenAI Chat
Completions (the ``openai`` SDK). Every preset below is one of them with a default endpoint
and API-key variable taken from the provider's own documentation (linked per entry).
Providers without verifiable official documentation are not listed; use
``openai-compatible`` or ``anthropic-compatible`` with your own ``base_url`` instead.

Only ``anthropic`` has a default model. Model names change too often to hard-code for
other providers, so ``ai.model`` is required for them.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass

ANTHROPIC = "anthropic"  # API format: Anthropic Messages
OPENAI = "openai"  # API format: OpenAI Chat Completions

DEFAULT_PROVIDER = "anthropic"
DEFAULT_MODEL = "claude-sonnet-5-5"


@dataclass(frozen=True)
class Preset:
    name: str
    api: str  # ANTHROPIC or OPENAI
    base_url: str | None  # None: the SDK's official endpoint; required for *-compatible
    api_key_env: str | None  # "" = no key needed; None = the user must set ai.api_key_env
    default_model: str | None
    extra: str  # pip extra that installs the SDK: keel-review[<extra>]
    docs: str
    base_url_required: bool = False


PRESETS: dict[str, Preset] = {
    p.name: p
    for p in (
        # https://platform.claude.com/docs/en/api/overview
        Preset(
            "anthropic",
            ANTHROPIC,
            None,
            "ANTHROPIC_API_KEY",
            DEFAULT_MODEL,
            "ai",
            "https://platform.claude.com/docs/en/api/overview",
        ),
        # https://github.com/openai/openai-python (OPENAI_API_KEY, SDK default endpoint)
        # https://developers.openai.com/api/reference/resources/chat
        Preset(
            "openai",
            OPENAI,
            None,
            "OPENAI_API_KEY",
            None,
            "openai",
            "https://developers.openai.com/api/reference/resources/chat",
        ),
        # https://ai.google.dev/gemini-api/docs/openai (now https://aistudio.google.com/docs/openai)
        Preset(
            "gemini",
            OPENAI,
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "GEMINI_API_KEY",
            None,
            "openai",
            "https://ai.google.dev/gemini-api/docs/openai",
        ),
        # https://api-docs.deepseek.com/ (base_url https://api.deepseek.com, DEEPSEEK_API_KEY)
        Preset(
            "deepseek",
            OPENAI,
            "https://api.deepseek.com",
            "DEEPSEEK_API_KEY",
            None,
            "openai",
            "https://api-docs.deepseek.com/",
        ),
        # https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope
        # Beijing endpoint; the docs also list workspace-specific and Singapore/Virginia
        # endpoints (dashscope-intl.aliyuncs.com) - set ai.base_url for those.
        Preset(
            "qwen",
            OPENAI,
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "DASHSCOPE_API_KEY",
            None,
            "openai",
            "https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope",
        ),
        # https://platform.moonshot.cn/docs/guide/start-using-kimi-api (international:
        # https://api.moonshot.ai/v1 per https://platform.moonshot.ai/docs/guide/start-using-kimi-api)
        Preset(
            "kimi",
            OPENAI,
            "https://api.moonshot.cn/v1",
            "MOONSHOT_API_KEY",
            None,
            "openai",
            "https://platform.moonshot.cn/docs/guide/start-using-kimi-api",
        ),
        # https://docs.bigmodel.cn/cn/guide/develop/openai/introduction (ZAI_API_KEY)
        Preset(
            "zhipu",
            OPENAI,
            "https://open.bigmodel.cn/api/paas/v4/",
            "ZAI_API_KEY",
            None,
            "openai",
            "https://docs.bigmodel.cn/cn/guide/develop/openai/introduction",
        ),
        # https://openrouter.ai/docs/quickstart
        Preset(
            "openrouter",
            OPENAI,
            "https://openrouter.ai/api/v1",
            "OPENROUTER_API_KEY",
            None,
            "openai",
            "https://openrouter.ai/docs/quickstart",
        ),
        # https://docs.ollama.com/api/openai-compatibility (local server, no key)
        Preset(
            "ollama",
            OPENAI,
            "http://localhost:11434/v1/",
            "",
            None,
            "openai",
            "https://docs.ollama.com/api/openai-compatibility",
        ),
        Preset(
            "openai-compatible",
            OPENAI,
            None,
            None,
            None,
            "openai",
            "https://developers.openai.com/api/reference/resources/chat",
            base_url_required=True,
        ),
        Preset(
            "anthropic-compatible",
            ANTHROPIC,
            None,
            None,
            None,
            "ai",
            "https://platform.claude.com/docs/en/api/overview",
            base_url_required=True,
        ),
    )
}


def suggest(name: str) -> str:
    close = difflib.get_close_matches(name, sorted(PRESETS), n=1)
    return f" (did you mean '{close[0]}'?)" if close else ""


def known(name: str) -> bool:
    return name in PRESETS
