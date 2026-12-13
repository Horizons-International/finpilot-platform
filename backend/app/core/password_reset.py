"""Small pure helpers for one-time password-reset credentials."""

import hashlib


def hash_reset_token(token: str) -> str:
    """Return a fixed-length digest; raw reset tokens are never stored."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
