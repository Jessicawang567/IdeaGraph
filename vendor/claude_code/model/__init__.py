"""
model/__init__.py — Re-exports from model submodules.

Import the most commonly used symbols directly from claude_code.model
rather than the submodules.
"""

from claude_code.model.model import (
    ALL_MODEL_CONFIGS,
    DEFAULT_MODEL,
    DEFAULT_OPUS_MODEL,
    DEFAULT_SONNET_MODEL,
    DEFAULT_HAIKU_MODEL,
    MODEL_ALIASES,
    MODEL_FAMILY_ALIASES,
    first_party_name_to_canonical,
    get_canonical_name,
    get_default_haiku_model,
    get_default_opus_model,
    get_default_sonnet_model,
    get_model_family,
    is_claude_3_5_model,
    is_claude_3_7_model,
    is_claude_4_model,
    is_claude_model,
    is_model_alias,
    normalize_model_string_for_api,
    resolve_model,
)

from claude_code.model.providers import (
    Provider,
    get_client_for_provider,
    get_client_from_env,
    get_provider,
    get_provider_from_env,
    is_first_party_anthropic_base_url,
)

__all__ = [
    # model.py
    "ALL_MODEL_CONFIGS",
    "DEFAULT_MODEL",
    "DEFAULT_OPUS_MODEL",
    "DEFAULT_SONNET_MODEL",
    "DEFAULT_HAIKU_MODEL",
    "MODEL_ALIASES",
    "MODEL_FAMILY_ALIASES",
    "first_party_name_to_canonical",
    "get_canonical_name",
    "get_default_haiku_model",
    "get_default_opus_model",
    "get_default_sonnet_model",
    "get_model_family",
    "is_claude_3_5_model",
    "is_claude_3_7_model",
    "is_claude_4_model",
    "is_claude_model",
    "is_model_alias",
    "normalize_model_string_for_api",
    "resolve_model",
    # providers.py
    "Provider",
    "get_client_for_provider",
    "get_client_from_env",
    "get_provider",
    "get_provider_from_env",
    "is_first_party_anthropic_base_url",
]
