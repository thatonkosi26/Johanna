"""Password hashing with the standard library's memory-hard scrypt.

Argon2id would be preferred, but it needs a third-party package (``argon2-cffi``) and new
dependencies require the owner's approval. scrypt (RFC 7914) is memory-hard and available in
``hashlib`` everywhere Johanna runs. The encoded form records its parameters, so a later move to
Argon2id can verify old hashes and re-hash on the next successful sign-in.

Encoded form: ``scrypt$<log2 n>$<r>$<p>$<salt b64>$<hash b64>``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256


@dataclass(frozen=True)
class ScryptParams:
    log2_n: int = 15  # n = 32768
    r: int = 8
    p: int = 1

    @property
    def maxmem(self) -> int:
        return 2 * 128 * self.r * (2**self.log2_n) + 1024 * 1024


PRODUCTION = ScryptParams()


class PasswordPolicyError(ValueError):
    """The password does not meet the policy (message is safe to show)."""


def check_policy(password: str, *, username: str = "") -> None:
    if not isinstance(password, str):
        raise PasswordPolicyError("Password must be text.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordPolicyError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordPolicyError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters.")
    if password.strip() != password or not password.strip():
        raise PasswordPolicyError("Password must not start or end with spaces.")
    if username and username.lower() in password.lower():
        raise PasswordPolicyError("Password must not contain the username.")
    if len(set(password)) < 5:
        raise PasswordPolicyError("Password is too repetitive.")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_password(password: str, params: ScryptParams = PRODUCTION) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**params.log2_n,
        r=params.r,
        p=params.p,
        maxmem=params.maxmem,
        dklen=32,
    )
    return f"scrypt${params.log2_n}${params.r}${params.p}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, log2_n, r, p, salt_b64, hash_b64 = encoded.split("$")
        if scheme != "scrypt":
            return False
        params = ScryptParams(int(log2_n), int(r), int(p))
        expected = base64.b64decode(hash_b64)
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt_b64),
            n=2**params.log2_n,
            r=params.r,
            p=params.p,
            maxmem=params.maxmem,
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest, expected)


def needs_rehash(encoded: str, params: ScryptParams = PRODUCTION) -> bool:
    try:
        scheme, log2_n, r, p, *_ = encoded.split("$")
    except ValueError:
        return True
    return scheme != "scrypt" or (int(log2_n), int(r), int(p)) != (
        params.log2_n,
        params.r,
        params.p,
    )


def generate_temporary_password() -> str:
    """A one-time password for administrator-created accounts and resets (shown once)."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    groups = ["".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(4)]
    return "-".join(groups)


def generate_setup_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4))
