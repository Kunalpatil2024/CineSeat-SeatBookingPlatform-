"""Password hashing and signed bearer-token helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

TOKEN_LIFETIME_SECONDS = 3600
PASSWORD_HASH_N = 2**15
PASSWORD_HASH_R = 8
PASSWORD_HASH_P = 1
PASSWORD_HASH_LENGTH = 64


class InvalidTokenError(ValueError):
    """Raised when a bearer token is invalid or expired."""


def get_auth_secret() -> bytes:
    secret = os.environ.get("CINESEAT_AUTH_SECRET", "")
    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError(
            "CINESEAT_AUTH_SECRET must be configured with at least 32 bytes."
        )
    return secret.encode("utf-8")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    password_hash = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=PASSWORD_HASH_N,
        r=PASSWORD_HASH_R,
        p=PASSWORD_HASH_P,
        dklen=PASSWORD_HASH_LENGTH,
        maxmem=64 * 1024 * 1024,
    )
    return "$".join(
        (
            "scrypt",
            str(PASSWORD_HASH_N),
            str(PASSWORD_HASH_R),
            str(PASSWORD_HASH_P),
            _encode(salt),
            _encode(password_hash),
        )
    )


def verify_password(password: str, encoded_hash: str) -> bool:
    try:
        algorithm, n, r, p, salt_text, hash_text = encoded_hash.split("$")
        if algorithm != "scrypt":
            return False
        expected_hash = _decode(hash_text)
        actual_hash = hashlib.scrypt(
            password.encode("utf-8"),
            salt=_decode(salt_text),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected_hash),
            maxmem=64 * 1024 * 1024,
        )
    except (ValueError, TypeError, OverflowError):
        return False
    return hmac.compare_digest(actual_hash, expected_hash)


def create_access_token(user_id: str) -> str:
    payload = {
        "sub": user_id,
        "exp": int(time.time()) + TOKEN_LIFETIME_SECONDS,
    }
    encoded_payload = _encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signature = hmac.new(
        get_auth_secret(), encoded_payload.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{encoded_payload}.{_encode(signature)}"


def verify_access_token(token: str) -> str:
    try:
        encoded_payload, encoded_signature = token.split(".")
        payload_bytes = encoded_payload.encode("ascii")
        signature = _decode(encoded_signature)
        expected_signature = hmac.new(
            get_auth_secret(), payload_bytes, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(signature, expected_signature):
            raise InvalidTokenError("Invalid bearer token.")

        payload = json.loads(_decode(encoded_payload))
        user_id = payload["sub"]
        expires_at = payload["exp"]
        if (
            not isinstance(user_id, str)
            or not user_id
            or not isinstance(expires_at, int)
            or expires_at <= int(time.time())
        ):
            raise InvalidTokenError("Invalid or expired bearer token.")
        return user_id
    except InvalidTokenError:
        raise
    except (
        KeyError,
        ValueError,
        TypeError,
        UnicodeDecodeError,
        json.JSONDecodeError,
    ) as error:
        raise InvalidTokenError("Invalid bearer token.") from error


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
