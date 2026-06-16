"""
auth.py — Port of src/utils/auth.ts

API key and credential resolution for the Anthropic Claude Code agent.
Supports first-party API key auth, Claude.ai OAuth, AWS Bedrock, Google Vertex AI,
and Azure/Foundry deployments.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class AuthError(Exception):
    """Raised when no usable credentials are found or they are invalid."""


# ---------------------------------------------------------------------------
# Auth-type detection  (mirrors getAPIProvider / getAuthTokenSource in TS)
# ---------------------------------------------------------------------------

# Valid auth-type literals
AUTH_TYPE_API_KEY = "apiKey"
AUTH_TYPE_CLAUDE_AI = "claude.ai"
AUTH_TYPE_BEDROCK = "bedrock"
AUTH_TYPE_VERTEX = "vertex"
AUTH_TYPE_FOUNDRY = "foundry"
AUTH_TYPE_AZURE = "azure"


def _is_env_truthy(val: str | None) -> bool:
    """Return True for '1', 'true', 'yes' (case-insensitive). Mirrors isEnvTruthy in TS."""
    if val is None:
        return False
    return val.strip().lower() in {"1", "true", "yes"}


def get_auth_type() -> str:
    """
    Return the active auth type for the current environment.

    Priority:
    1. Bedrock  (CLAUDE_CODE_USE_BEDROCK)
    2. Vertex   (CLAUDE_CODE_USE_VERTEX)
    3. Foundry  (CLAUDE_CODE_USE_FOUNDRY)
    4. Claude.ai OAuth  (CLAUDE_CODE_OAUTH_TOKEN present)
    5. API key
    """
    if _is_env_truthy(os.environ.get("CLAUDE_CODE_USE_BEDROCK")):
        return AUTH_TYPE_BEDROCK
    if _is_env_truthy(os.environ.get("CLAUDE_CODE_USE_VERTEX")):
        return AUTH_TYPE_VERTEX
    if _is_env_truthy(os.environ.get("CLAUDE_CODE_USE_FOUNDRY")):
        return AUTH_TYPE_FOUNDRY
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return AUTH_TYPE_CLAUDE_AI
    return AUTH_TYPE_API_KEY


# ---------------------------------------------------------------------------
# API key resolution
# ---------------------------------------------------------------------------

def get_api_key_source() -> str | None:
    """
    Return where the API key came from, or None if no key is available.

    Possible values:
    - "environmentVariable" — ANTHROPIC_API_KEY env var
    - "keychain"            — OS keyring / macOS keychain
    - "config"              — ~/.claude/.credentials.json or global config
    - None                  — no key found
    """
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "environmentVariable"
    key_from_keyring = _get_api_key_from_keyring()
    if key_from_keyring:
        return "keychain"
    key_from_config = _get_api_key_from_config()
    if key_from_config:
        return "config"
    return None


def get_api_key() -> str | None:
    """
    Return the Anthropic API key, checking sources in priority order:
    1. ANTHROPIC_API_KEY environment variable
    2. OS keyring / macOS keychain
    3. ~/.claude/.credentials.json config file
    """
    env_key = os.environ.get("ANTHROPIC_API_KEY")
    if env_key:
        return env_key

    keyring_key = _get_api_key_from_keyring()
    if keyring_key:
        return keyring_key

    config_key = _get_api_key_from_config()
    if config_key:
        return config_key

    return None


def is_api_key_valid(key: str) -> bool:
    """
    Basic format check for an Anthropic API key.
    Valid keys start with 'sk-ant-' and contain only alphanumeric chars, dashes, underscores.
    """
    if not key:
        return False
    if not key.startswith("sk-ant-"):
        return False
    return bool(re.match(r"^[a-zA-Z0-9\-_]+$", key))


# ---------------------------------------------------------------------------
# Internal key-lookup helpers
# ---------------------------------------------------------------------------

def _get_api_key_from_keyring() -> str | None:
    """Try to retrieve the API key from the OS keyring (keyring library)."""
    try:
        import keyring  # type: ignore[import]
        service = "claude-code"
        username = os.environ.get("USER") or os.environ.get("USERNAME") or "default"
        value = keyring.get_password(service, username)
        return value or None
    except Exception:
        return None


def _get_credentials_file_path() -> Path:
    """Return the path to the credentials JSON file."""
    claude_home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(
        Path.home(), ".claude"
    )
    return Path(claude_home) / ".credentials.json"


def _get_api_key_from_config() -> str | None:
    """Read the API key from the credentials / global config file."""
    creds_path = _get_credentials_file_path()
    if creds_path.exists():
        try:
            data = json.loads(creds_path.read_text(encoding="utf-8"))
            return data.get("primaryApiKey") or None
        except Exception:
            pass
    return None


# ---------------------------------------------------------------------------
# Provider-specific credential kwargs builders
# ---------------------------------------------------------------------------

def get_bedrock_client_kwargs() -> dict[str, Any]:
    """
    Build kwargs for creating an anthropic.AnthropicBedrock client.

    Reads from environment:
    - AWS_REGION / AWS_DEFAULT_REGION
    - AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_SESSION_TOKEN
    """
    kwargs: dict[str, Any] = {}

    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
    if region:
        kwargs["aws_region"] = region

    access_key = os.environ.get("AWS_ACCESS_KEY_ID")
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY")
    session_token = os.environ.get("AWS_SESSION_TOKEN")

    if access_key:
        kwargs["aws_access_key"] = access_key
    if secret_key:
        kwargs["aws_secret_key"] = secret_key
    if session_token:
        kwargs["aws_session_token"] = session_token

    return kwargs


def get_vertex_client_kwargs() -> dict[str, Any]:
    """
    Build kwargs for creating an anthropic.AnthropicVertex client.

    Reads from environment:
    - CLOUD_ML_REGION / ANTHROPIC_VERTEX_REGION (GCP region)
    - ANTHROPIC_VERTEX_PROJECT_ID / GCLOUD_PROJECT / GOOGLE_CLOUD_PROJECT
    """
    kwargs: dict[str, Any] = {}

    region = (
        os.environ.get("CLOUD_ML_REGION")
        or os.environ.get("ANTHROPIC_VERTEX_REGION")
    )
    if region:
        kwargs["region"] = region

    project_id = (
        os.environ.get("ANTHROPIC_VERTEX_PROJECT_ID")
        or os.environ.get("GCLOUD_PROJECT")
        or os.environ.get("GOOGLE_CLOUD_PROJECT")
    )
    if project_id:
        kwargs["project_id"] = project_id

    return kwargs


# ---------------------------------------------------------------------------
# Unified credential resolver
# ---------------------------------------------------------------------------

def resolve_credentials() -> dict[str, Any]:
    """
    Return the full credential dict suitable for passing to the Anthropic SDK client.

    Raises AuthError when no credentials are available.

    The returned dict has different shapes per auth type:

    - API key:  {"api_key": "<key>"}
    - Claude.ai OAuth: {"auth_token": "<token>"}
    - Bedrock:  {"provider": "bedrock", **bedrock_kwargs}
    - Vertex:   {"provider": "vertex", **vertex_kwargs}
    - Foundry:  {"base_url": "<foundry_base_url>", "api_key": "<key>"}
    """
    auth_type = get_auth_type()

    if auth_type == AUTH_TYPE_BEDROCK:
        return {"provider": "bedrock", **get_bedrock_client_kwargs()}

    if auth_type == AUTH_TYPE_VERTEX:
        return {"provider": "vertex", **get_vertex_client_kwargs()}

    if auth_type == AUTH_TYPE_FOUNDRY:
        base_url = os.environ.get("ANTHROPIC_BASE_URL") or os.environ.get(
            "CLAUDE_CODE_FOUNDRY_BASE_URL"
        )
        if not base_url:
            raise AuthError(
                "Foundry auth requires ANTHROPIC_BASE_URL or "
                "CLAUDE_CODE_FOUNDRY_BASE_URL to be set."
            )
        api_key = get_api_key() or os.environ.get("ANTHROPIC_AUTH_TOKEN", "")
        return {"provider": "foundry", "base_url": base_url, "api_key": api_key}

    if auth_type == AUTH_TYPE_CLAUDE_AI:
        oauth_token = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") or os.environ.get(
            "ANTHROPIC_AUTH_TOKEN"
        )
        if not oauth_token:
            raise AuthError(
                "Claude.ai OAuth auth is active but no token was found. "
                "Set CLAUDE_CODE_OAUTH_TOKEN."
            )
        return {"auth_token": oauth_token}

    # API key path
    key = get_api_key()
    if not key:
        raise AuthError(
            "No Anthropic API key found. Provide one via:\n"
            "  - ANTHROPIC_API_KEY environment variable\n"
            "  - OS keyring (service='claude-code')\n"
            "  - ~/.claude/.credentials.json (primaryApiKey field)\n"
            "Or authenticate with a third-party provider by setting "
            "CLAUDE_CODE_USE_BEDROCK, CLAUDE_CODE_USE_VERTEX, or "
            "CLAUDE_CODE_USE_FOUNDRY."
        )
    return {"api_key": key}
