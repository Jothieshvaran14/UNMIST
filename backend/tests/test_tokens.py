"""Access tokens: the accepted format, and everything that must be refused.

Tokens are built by hand here, so the tests pin the format itself. Changing the
JWT library must neither sign people out nor accept anything new.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest
from app.config import get_settings
from app.security.tokens import TokenError, create_access_token, decode_access_token


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _token(*, header=None, key=None, digest=hashlib.sha256, **changes) -> str:
    settings = get_settings()
    now = int(time.time())
    claims = {
        "sub": "user-1",
        "iat": now,
        "nbf": now,
        "exp": now + 600,
        "aud": settings.token_audience,
        "typ": "access",
        "jti": "0",
        **changes,
    }
    claims = {name: value for name, value in claims.items() if value is not None}
    header = header or {"alg": "HS256", "typ": "JWT"}
    signed = ".".join(_b64(json.dumps(part).encode()) for part in (header, claims))
    key = (key or settings.secret_key).encode()
    return f"{signed}.{_b64(hmac.new(key, signed.encode(), digest).digest())}"


def test_a_token_in_the_standard_format_is_accepted():
    assert decode_access_token(_token())["sub"] == "user-1"


def test_created_tokens_carry_their_claims():
    claims = decode_access_token(create_access_token("user-1", org_id="o", role="admin"))
    assert (claims["sub"], claims["org_id"], claims["role"]) == ("user-1", "o", "admin")
    assert claims["exp"] - claims["iat"] == get_settings().access_token_ttl_seconds


@pytest.mark.parametrize(
    "changes",
    [
        {"exp": 1},
        {"exp": None},
        {"exp": "soon"},
        {"nbf": 99999999999},
        {"aud": "someone-else"},
        {"aud": None},
        {"typ": "refresh"},
        {"sub": None},
        {"sub": ""},
        {"sub": 5},
        {"key": "another-secret-key-0123456789-0123456789"},
        {"digest": hashlib.sha512, "header": {"alg": "HS512", "typ": "JWT"}},
        {"header": {"alg": "none", "typ": "JWT"}},
        {"header": {"typ": "JWT"}},
    ],
    ids=str,
)
def test_a_wrong_token_is_refused(changes):
    with pytest.raises(TokenError):
        decode_access_token(_token(**changes))


@pytest.mark.parametrize("token", ["", "x", "a.b.c", "é.é.é", "..", "=.=.=", "W10.W10.W10"])
def test_garbage_is_refused(token):
    with pytest.raises(TokenError):
        decode_access_token(token)


def test_an_unsigned_token_is_refused():
    unsigned = _token(header={"alg": "none", "typ": "JWT"}).rsplit(".", 1)[0] + "."
    with pytest.raises(TokenError):
        decode_access_token(unsigned)
