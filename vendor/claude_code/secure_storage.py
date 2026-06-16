"""Secure credential storage.

Port of src/utils/secureStorage/.

Primary backend: the Python ``keyring`` package, which delegates to the
OS credential store (macOS Keychain, Windows Credential Manager,
libsecret / KWallet on Linux).

Fallback: when the ``keyring`` package is not installed, or when it raises
``NoKeyringError`` (e.g. a headless server with no keyring daemon), credentials
are stored in ``~/.claude/.credentials.json`` with file permissions restricted
to 0o600.  A one-time warning is emitted via Python's ``warnings`` module so
the caller is aware of the downgrade.

Mirrors the TS pattern:
  * macOS  → KeychainStorage with PlainTextStorage fallback
  * other  → PlainTextStorage directly

Public API
----------
Low-level::

    store_secret(service, key, value)
    retrieve_secret(service, key) -> str | None
    delete_secret(service, key)

Convenience wrappers::

    store_api_key(key)        / retrieve_api_key() -> str | None
    store_oauth_token(token)  / retrieve_oauth_token() -> str | None
"""

from __future__ import annotations

import json
import logging
import os
import warnings
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Service name and field keys used by the convenience wrappers
_SERVICE_NAME = "claude-code"
_API_KEY_FIELD = "api_key"
_OAUTH_TOKEN_FIELD = "oauth_token"

# ---------------------------------------------------------------------------
# keyring availability probe
# ---------------------------------------------------------------------------

_KEYRING_AVAILABLE = False
_keyring: Any = None
_NoKeyringError: type[Exception] = Exception   # fallback type for isinstance checks

try:
    import keyring as _keyring_module  # type: ignore[import]
    import keyring.errors as _keyring_errors_module  # type: ignore[import]

    _keyring = _keyring_module
    _NoKeyringError = getattr(
        _keyring_errors_module, "NoKeyringError", Exception
    )
    _KEYRING_AVAILABLE = True
except ImportError:
    pass


# ---------------------------------------------------------------------------
# Fallback plain-text JSON storage (~/.claude/.credentials.json)
# ---------------------------------------------------------------------------
# Mirrors the TS plainTextStorage implementation.


def _fallback_path() -> Path:
    """Return the fallback credentials file path."""
    env_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if env_dir:
        base = Path(env_dir).expanduser().resolve()
    else:
        base = Path.home() / ".claude"
    return base / ".credentials.json"


def _read_fallback() -> dict[str, Any]:
    path = _fallback_path()
    try:
        text = path.read_text(encoding="utf-8")
        return json.loads(text)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        logger.warning("Credentials fallback file is corrupt; treating as empty.")
        return {}


def _write_fallback(data: dict[str, Any]) -> None:
    path = _fallback_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    # Restrict to owner-only on POSIX to reduce exposure
    try:
        os.chmod(path, 0o600)
    except (NotImplementedError, AttributeError, OSError):
        pass


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def store_secret(service: str, key: str, value: str) -> None:
    """Store *value* in the OS keychain under (*service*, *key*).

    Falls back to a local JSON file with a warning if the keyring backend is
    unavailable.
    """
    if _KEYRING_AVAILABLE:
        try:
            _keyring.set_password(service, key, value)
            return
        except _NoKeyringError:
            warnings.warn(
                "No system keyring backend available — storing credential in "
                f"plaintext fallback file {_fallback_path()}.  "
                "Consider installing a keyring backend "
                "(e.g. 'pip install keyring secretstorage').",
                UserWarning,
                stacklevel=2,
            )
        except Exception as exc:
            logger.warning(
                "keyring.set_password(%r, %r) failed (%s); using fallback.",
                service,
                key,
                exc,
            )

    # Write to the JSON fallback
    data = _read_fallback()
    data.setdefault(service, {})[key] = value
    _write_fallback(data)


def retrieve_secret(service: str, key: str) -> str | None:
    """Retrieve a secret from the OS keychain or the fallback file.

    Returns ``None`` if not found in either backend.
    """
    if _KEYRING_AVAILABLE:
        try:
            value = _keyring.get_password(service, key)
            if value is not None:
                return value
            # Not in keyring — check fallback in case it was stored there
        except _NoKeyringError:
            pass
        except Exception as exc:
            logger.warning(
                "keyring.get_password(%r, %r) failed (%s); trying fallback.",
                service,
                key,
                exc,
            )

    return _read_fallback().get(service, {}).get(key)


def delete_secret(service: str, key: str) -> None:
    """Delete a secret from both the OS keychain and the fallback file.

    Silently ignores "not found" errors in either backend.
    """
    if _KEYRING_AVAILABLE:
        try:
            _keyring.delete_password(service, key)
        except _NoKeyringError:
            pass
        except Exception:
            # PasswordDeleteError (entry didn't exist) or other transient error
            pass

    # Also scrub from the fallback file so stale entries don't linger
    data = _read_fallback()
    ns = data.get(service, {})
    if key in ns:
        del ns[key]
        if not ns:
            data.pop(service, None)
        _write_fallback(data)


# ---------------------------------------------------------------------------
# Convenience wrappers
# ---------------------------------------------------------------------------


def store_api_key(key: str) -> None:
    """Store *key* as the primary API key for ``claude-code``."""
    store_secret(_SERVICE_NAME, _API_KEY_FIELD, key)


def retrieve_api_key() -> str | None:
    """Return the stored primary API key, or ``None`` if absent."""
    return retrieve_secret(_SERVICE_NAME, _API_KEY_FIELD)


def delete_api_key() -> None:
    """Remove the stored primary API key."""
    delete_secret(_SERVICE_NAME, _API_KEY_FIELD)


def store_oauth_token(token: str) -> None:
    """Store *token* as the OAuth access/refresh token blob."""
    store_secret(_SERVICE_NAME, _OAUTH_TOKEN_FIELD, token)


def retrieve_oauth_token() -> str | None:
    """Return the stored OAuth token, or ``None`` if absent."""
    return retrieve_secret(_SERVICE_NAME, _OAUTH_TOKEN_FIELD)


def delete_oauth_token() -> None:
    """Remove the stored OAuth token."""
    delete_secret(_SERVICE_NAME, _OAUTH_TOKEN_FIELD)


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


def get_storage_backend_name() -> str:
    """Return a human-readable name of the active primary backend.

    Used by /status and onboarding to tell the user where credentials live.
    """
    if _KEYRING_AVAILABLE:
        try:
            backend = _keyring.get_keyring()
            return getattr(backend, "name", type(backend).__name__)
        except Exception:
            pass
    return f"plaintext ({_fallback_path()})"
