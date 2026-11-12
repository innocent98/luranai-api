"""Tests for updated security utilities."""

from unittest.mock import MagicMock

import pytest


class TestCreateAccessToken:
    def test_includes_jti_claim(self):
        from app.core.security import create_access_token
        import jwt
        from app.core.config import settings

        token = create_access_token(subject="user-123")
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        assert "jti" in payload
        assert len(payload["jti"]) > 10

    def test_jti_unique_per_token(self):
        from app.core.security import create_access_token
        import jwt
        from app.core.config import settings

        t1 = create_access_token(subject="user-123")
        t2 = create_access_token(subject="user-123")
        p1 = jwt.decode(t1, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        p2 = jwt.decode(t2, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        assert p1["jti"] != p2["jti"]


class TestCreateRefreshToken:
    def test_creates_token_and_hash(self):
        from app.core.security import create_refresh_token

        token, token_hash = create_refresh_token()
        assert isinstance(token, str)
        assert len(token) > 20
        assert isinstance(token_hash, str)
        assert len(token_hash) == 64

    def test_hash_is_deterministic_for_same_token(self):
        import hashlib
        from app.core.security import create_refresh_token

        token, token_hash = create_refresh_token()
        expected = hashlib.sha256(token.encode()).hexdigest()
        assert token_hash == expected


class TestCookieHelpers:
    def test_set_auth_cookies(self):
        from app.core.security import set_auth_cookies

        response = MagicMock()
        set_auth_cookies(response, "access-tok", "refresh-tok")

        assert response.set_cookie.call_count == 2
        calls = response.set_cookie.call_args_list

        access_call = calls[0]
        assert access_call.kwargs["key"] == "access_token"
        assert access_call.kwargs["value"] == "access-tok"
        assert access_call.kwargs["httponly"] is True
        assert access_call.kwargs["secure"] is True
        assert access_call.kwargs["samesite"] == "lax"

        refresh_call = calls[1]
        assert refresh_call.kwargs["key"] == "refresh_token"
        assert refresh_call.kwargs["value"] == "refresh-tok"
        assert refresh_call.kwargs["httponly"] is True
        assert "/auth/refresh" in refresh_call.kwargs["path"]

    def test_clear_auth_cookies(self):
        from app.core.security import clear_auth_cookies

        response = MagicMock()
        clear_auth_cookies(response)

        assert response.delete_cookie.call_count == 2


class TestJoseTokenCompatibility:
    """Tokens minted by the old python-jose path must still verify under PyJWT.

    The token below is assembled by hand (base64url + HMAC-SHA256) exactly as
    python-jose emitted it: compact JSON header ``{"alg":"HS256","typ":"JWT"}``,
    compact JSON claims, same signing secret. No JWT library is involved in
    building it, so this proves wire-format compatibility across the swap.
    """

    @staticmethod
    def _hand_mint(claims: dict, secret: str, header: dict | None = None) -> str:
        import base64
        import hashlib
        import hmac
        import json

        def b64(raw: bytes) -> str:
            return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

        hdr = header or {"alg": "HS256", "typ": "JWT"}
        signing_input = (
            b64(json.dumps(hdr, separators=(",", ":")).encode())
            + "."
            + b64(json.dumps(claims, separators=(",", ":")).encode())
        )
        sig = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
        return signing_input + "." + b64(sig)

    def test_legacy_format_token_decodes(self):
        import time

        import jwt

        from app.core.config import settings

        claims = {
            "exp": int(time.time()) + 600,
            "sub": "user-123",
            "jti": "legacy-jti-1",
            "auth_type": "customer",
        }
        token = self._hand_mint(claims, settings.SECRET_KEY)
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        assert payload == claims

    def test_new_token_is_plain_hs256_compact_jwt(self):
        import jwt

        from app.core.config import settings
        from app.core.security import create_access_token

        token = create_access_token(subject="user-123")
        assert isinstance(token, str)
        assert token.count(".") == 2
        assert jwt.get_unverified_header(token)["alg"] == settings.ALGORITHM

    def test_expired_token_raises_expired_signature_error(self):
        import time

        import jwt

        from app.core.config import settings

        token = self._hand_mint({"exp": int(time.time()) - 5, "sub": "u"}, settings.SECRET_KEY)
        with pytest.raises(jwt.ExpiredSignatureError):
            jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        # Callers catch the base class; the subclass relationship must hold.
        assert issubclass(jwt.ExpiredSignatureError, jwt.PyJWTError)

    def test_wrong_secret_garbage_and_alg_none_are_rejected(self):
        import time

        import jwt

        from app.core.config import settings

        exp = int(time.time()) + 600
        wrong = self._hand_mint({"exp": exp, "sub": "u"}, "not-the-secret")
        with pytest.raises(jwt.PyJWTError):
            jwt.decode(wrong, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        with pytest.raises(jwt.PyJWTError):
            jwt.decode("not.a.jwt", settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        unsigned = self._hand_mint({"exp": exp, "sub": "u"}, "", {"alg": "none", "typ": "JWT"})
        with pytest.raises(jwt.PyJWTError):
            jwt.decode(unsigned, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
