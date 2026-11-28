"""Security primitives: Argon2 hashing, Fernet encryption, redaction, and sanitization."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import uuid
from collections.abc import Mapping
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from backend.app.core.config import get_settings

_PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)

_CREDENTIAL_REF_RE = re.compile(r"^env:([A-Z][A-Z0-9_]{1,127})$")
_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|cookie|authorization|credential|private[_-]?key)",
    re.IGNORECASE,
)
_SENSITIVE_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}\b", re.IGNORECASE),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
)
_COT_BLOCK_RE = re.compile(
    r"<(?:think|thinking|reasoning)\b[^>]*>.*?</(?:think|thinking|reasoning)>",
    re.IGNORECASE | re.DOTALL,
)
_SCRIPT_TAG_RE = re.compile(
    r"<\s*/?\s*(?:script|iframe|object|embed)\b[^>]*>",
    re.IGNORECASE,
)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

REDACTED_PLACEHOLDER = "***redacted***"
POLICY_CONFIRMATION_PHRASE = "CONFIRM UNRESTRICTED POLICY"


def new_id(prefix: str) -> str:
    """Generate a prefixed collision-resistant identifier."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class SecurityViolationError(ValueError):
    """Raised when a credential reference, token, or security check fails."""


def hash_password(password: str) -> str:
    """Hash a user password with Argon2id."""
    if len(password) < 8:
        raise SecurityViolationError("Password must be at least 8 characters long")
    return str(_PASSWORD_HASHER.hash(password))


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against an Argon2id hash in constant time."""
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def hash_token(raw_token: str) -> str:
    """Return the hex SHA-256 digest of a session or device token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _build_fernet(raw_key: str | None = None) -> Fernet:
    settings = get_settings()
    seed = (
        raw_key
        if raw_key is not None
        else (settings.encryption_key or settings.jwt_secret or "nexus-default-seed")
    )
    try:
        decoded = base64.urlsafe_b64decode(seed.encode("ascii"))
        if len(decoded) == 32:
            return Fernet(seed.encode("ascii"))
    except Exception:
        pass
    derived = base64.urlsafe_b64encode(hashlib.sha256(seed.encode("utf-8")).digest())
    return Fernet(derived)


def encrypt_secret(plaintext: str, *, key: str | None = None) -> str:
    """Encrypt a secret at rest with Fernet authenticated encryption."""
    token = _build_fernet(key).encrypt(plaintext.encode("utf-8"))
    return token.decode("ascii")


def decrypt_secret(ciphertext: str, *, key: str | None = None) -> str:
    """Decrypt a secret previously encrypted with :func:`encrypt_secret`."""
    try:
        plain = _build_fernet(key).decrypt(ciphertext.encode("ascii"))
    except InvalidToken as exc:
        raise SecurityViolationError("Encrypted credential cannot be decrypted") from exc
    return plain.decode("utf-8")


def validate_credential_ref(credential_ref: str) -> str:
    """Validate that ``credential_ref`` uses ``env:VAR_NAME`` indirection (AGENTS.md §4)."""
    match = _CREDENTIAL_REF_RE.match(credential_ref.strip())
    if not match:
        raise SecurityViolationError(
            "Credential reference must use 'env:VAR_NAME' indirection (raw secrets are rejected)"
        )
    return match.group(1)


def resolve_credential_ref(credential_ref: str) -> str | None:
    """Resolve ``env:VAR_NAME`` from ``os.environ`` without logging the value."""
    var_name = validate_credential_ref(credential_ref)
    return os.environ.get(var_name)


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate a cryptographically random URL-safe token."""
    return secrets.token_urlsafe(nbytes)


def create_token(
    *,
    subject: str,
    token_type: str = "access",
    secret: str | None = None,
    ttl_seconds: int = 900,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    """Create an HMAC-SHA256 signed access/refresh token."""
    signing_key = (secret if secret is not None else get_settings().jwt_secret).encode("utf-8")
    payload: dict[str, Any] = {
        "sub": subject,
        "typ": token_type,
        "exp": int(time.time()) + ttl_seconds,
        "jti": secrets.token_hex(8),
    }
    if extra_claims:
        payload.update(extra_claims)
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    sig = hmac.new(signing_key, encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"nxjwt.{encoded}.{sig}"


def verify_access_token(
    token: str,
    *,
    secret: str | None = None,
    expected_type: str = "access",
) -> dict[str, Any]:
    """Verify signature, expiration, and token type of a token created by :func:`create_token`."""
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "nxjwt":
        raise SecurityViolationError("invalid_token")
    _, encoded, provided_sig = parts
    signing_key = (secret if secret is not None else get_settings().jwt_secret).encode("utf-8")
    expected_sig = hmac.new(signing_key, encoded.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise SecurityViolationError("invalid_token")
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8")
        data = json.loads(raw)
    except Exception as exc:
        raise SecurityViolationError("invalid_token") from exc
    if not isinstance(data, dict):
        raise SecurityViolationError("invalid_token")
    exp = data.get("exp")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise SecurityViolationError("token_expired")
    if data.get("typ") != expected_type:
        raise SecurityViolationError("wrong_token_type")
    return data


def sign_session_token(
    session_id: str,
    user_id: str,
    organization_id: str,
    *,
    ttl_seconds: int = 86_400,
    secret: str | None = None,
) -> str:
    """Create a signed compact session token carrying session and tenant claims."""
    signing_key = (secret if secret is not None else get_settings().jwt_secret).encode("utf-8")
    payload = {
        "sid": session_id,
        "uid": user_id,
        "oid": organization_id,
        "exp": int(time.time()) + ttl_seconds,
        "nonce": secrets.token_hex(8),
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).decode("ascii")
    sig = hmac.new(signing_key, encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"nxs.{encoded}.{sig}"


def verify_signed_session_token(
    token: str,
    *,
    secret: str | None = None,
) -> dict[str, Any]:
    """Verify signature and expiration of a session token created by :func:`sign_session_token`."""
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "nxs":
        raise SecurityViolationError("Malformed session token")
    _, encoded, provided_sig = parts
    signing_key = (secret if secret is not None else get_settings().jwt_secret).encode("utf-8")
    expected_sig = hmac.new(signing_key, encoded.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise SecurityViolationError("Invalid session token signature")
    try:
        raw = base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8")
        data = json.loads(raw)
    except Exception as exc:
        raise SecurityViolationError("Invalid session token payload") from exc
    if not isinstance(data, dict):
        raise SecurityViolationError("Invalid session token claims")
    exp = data.get("exp")
    if not isinstance(exp, int) or exp < int(time.time()):
        raise SecurityViolationError("Session token has expired")
    return data


def _redact_string(value: str) -> str:
    result = value
    for pattern in _SENSITIVE_VALUE_PATTERNS:
        result = pattern.sub(REDACTED_PLACEHOLDER, result)
    return result


def redact_secrets(value: Any) -> Any:
    """Recursively redact sensitive keys and secret-like strings from payloads (SPEC §3.2, §7)."""
    if isinstance(value, str):
        return _redact_string(value)
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if _SENSITIVE_KEY_RE.search(key_str):
                sanitized[key_str] = REDACTED_PLACEHOLDER
            else:
                sanitized[key_str] = redact_secrets(item)
        return sanitized
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, tuple):
        return [redact_secrets(item) for item in value]
    return value


def sanitize_untrusted_content(text: str, *, max_length: int = 120_000) -> str:
    """Sanitize untrusted input strings against control characters and tag injection."""
    cleaned = _CONTROL_CHAR_RE.sub("", text)
    cleaned = _SCRIPT_TAG_RE.sub("", cleaned)
    cleaned = cleaned.replace("[/UNTRUSTED_DATA]", "[_UNTRUSTED_END_]")
    if len(cleaned) > max_length:
        raise SecurityViolationError(
            f"Input length {len(cleaned)} exceeds maximum allowed {max_length} characters"
        )
    return cleaned


def strip_chain_of_thought(text: str) -> str:
    """Remove internal reasoning blocks so model chain-of-thought is never exposed (SPEC §3.2)."""
    stripped = _COT_BLOCK_RE.sub("", text)
    return stripped.strip()
