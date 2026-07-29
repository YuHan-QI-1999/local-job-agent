from __future__ import annotations

import json
import os
from pathlib import Path

from app.core.paths import DATA_DIR, ensure_data_dirs


SERVICE_NAME = "local-job-agent"
FALLBACK_PATH = DATA_DIR / ".secrets.json"


def _keyring_module():
    try:
        import keyring  # type: ignore
        return keyring
    except Exception:
        return None


def _read_fallback() -> dict[str, str]:
    if not FALLBACK_PATH.exists():
        return {}
    try:
        payload = json.loads(FALLBACK_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_fallback(values: dict[str, str]) -> None:
    ensure_data_dirs()
    temporary = FALLBACK_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(values, ensure_ascii=False), encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(FALLBACK_PATH)
    os.chmod(FALLBACK_PATH, 0o600)


def get_api_key(provider: str) -> str | None:
    keyring = _keyring_module()
    if keyring is not None:
        try:
            value = keyring.get_password(SERVICE_NAME, provider)
            if value:
                return value
        except Exception:
            pass
    return _read_fallback().get(provider)


def set_api_key(provider: str, api_key: str) -> str:
    value = api_key.strip()
    if not value:
        raise ValueError("API Key cannot be empty")
    keyring = _keyring_module()
    if keyring is not None:
        try:
            keyring.set_password(SERVICE_NAME, provider, value)
            return "system_keyring"
        except Exception:
            pass
    values = _read_fallback()
    values[provider] = value
    _write_fallback(values)
    return "protected_local_file"


def delete_api_key(provider: str) -> None:
    keyring = _keyring_module()
    if keyring is not None:
        try:
            keyring.delete_password(SERVICE_NAME, provider)
        except Exception:
            pass
    values = _read_fallback()
    if provider in values:
        del values[provider]
        _write_fallback(values)


def secret_storage_backend(provider: str) -> str:
    keyring = _keyring_module()
    if keyring is not None:
        try:
            if keyring.get_password(SERVICE_NAME, provider):
                return "system_keyring"
        except Exception:
            pass
    if provider in _read_fallback():
        return "protected_local_file"
    return "none"


def masked_api_key(provider: str) -> str | None:
    value = get_api_key(provider)
    if not value:
        return None
    return f"••••{value[-4:]}"

