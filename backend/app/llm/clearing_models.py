"""用户可选的「清标」抽取模型 slug → LiteLLM 模型 ID（DeepSeek OpenAI 兼容）。"""

from __future__ import annotations

# 与 DeepSeek API / LiteLLM 文档中的 V4 名称对齐（见 api-docs.deepseek.com）
CLEARING_MODEL_LITELLM: dict[str, str] = {
    "deepseek-v4-flash": "deepseek/deepseek-v4-flash",
    "deepseek-v4-pro": "deepseek/deepseek-v4-pro",
}

CLEARING_MODEL_LABELS_ZH: dict[str, str] = {
    "deepseek-v4-flash": "DeepSeek V4 Flash（快）",
    "deepseek-v4-pro": "DeepSeek V4 Pro（强）",
}

DEFAULT_CLEARING_MODEL_SLUG = "deepseek-v4-flash"


def resolve_clearing_litellm_model(slug: str) -> str:
    key = slug.strip().lower()
    mapped = CLEARING_MODEL_LITELLM.get(key)
    if not mapped:
        allowed = ", ".join(sorted(CLEARING_MODEL_LITELLM.keys()))
        raise ValueError(f"不支持的清标模型 slug: {slug!r}，允许: {allowed}")
    return mapped


def public_clearing_models() -> list[dict[str, str]]:
    return [{"id": k, "label": CLEARING_MODEL_LABELS_ZH.get(k, k), "litellm": v} for k, v in CLEARING_MODEL_LITELLM.items()]
