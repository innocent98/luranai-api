"""Signed preview tokens: who may mint one, what it claims, and that nothing else can forge one."""

import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core.config import settings
from app.db.models.site import Site, SiteStatus
from app.db.models.user import UserRole
from tests.site_builder.conftest import URL, create_site, new_tenant
from tests.site_builder.public_helpers import (  # noqa: F401  (autouse fixture)
    BASE,
    add_draft,
    public_api_settings,
    published_site,
)


def _pem(key: Ed25519PrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


@pytest.fixture
def signing(monkeypatch):
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", _pem(key))
    monkeypatch.setattr(settings, "SITE_PREVIEW_KEY_ID", "k-test")
    monkeypatch.setattr(settings, "SITE_PREVIEW_TTL_SECONDS", 900)
    return key


def mint(client, headers, site_id, **body):
    return client.post(f"{URL}/{site_id}/preview-token", json=body, headers=headers)


def token_of(response) -> str:
    return parse_qs(urlsplit(response.json()["data"]["url"]).query)["pt"][0]


def verify(token, key: Ed25519PrivateKey, **kw):
    return jwt.decode(
        token,
        key.public_key(),
        algorithms=["EdDSA"],
        audience="luran-renderer-preview",
        issuer="luran-api",
        **kw,
    )


def test_the_token_is_an_eddsa_jwt_with_the_contract_header_and_claims(
    pg_client, db_session, signing
):
    tenant, _, headers, site = published_site(pg_client, db_session)
    draft = add_draft(db_session, tenant, site["id"])
    r = mint(pg_client, headers, site["id"], path="/about")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    token = token_of(r)
    header = jwt.get_unverified_header(token)
    assert header == {"alg": "EdDSA", "typ": "luran-preview", "kid": "k-test"}
    claims = verify(token, signing)
    assert claims["iss"] == "luran-api" and claims["aud"] == "luran-renderer-preview"
    assert claims["sub"] == site["id"] and claims["ver"] == str(draft)  # the current draft
    assert claims["exp"] - claims["iat"] == 900 <= 1800
    assert len(claims["jti"]) >= 16
    assert abs(claims["iat"] - time.time()) < 30
    assert data["version_id"] == str(draft)
    split = urlsplit(data["url"])
    assert split.scheme == "https" and split.netloc == f"{site['slug']}.{BASE}"
    assert split.path == "/about" and parse_qs(split.query)["preview"] == ["1"]
    assert data["expiresAt"] == datetime.fromtimestamp(claims["exp"], UTC).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def test_a_specific_version_of_the_same_site_can_be_previewed_and_each_token_is_unique(
    pg_client, db_session, signing
):
    _, _, headers, site = published_site(pg_client, db_session)
    published = site["published_version_id"]
    a = mint(pg_client, headers, site["id"], version_id=published)
    b = mint(pg_client, headers, site["id"], version_id=published)
    assert verify(token_of(a), signing)["ver"] == published
    assert verify(token_of(a), signing)["jti"] != verify(token_of(b), signing)["jti"]


def test_the_lifetime_is_capped_at_thirty_minutes_whatever_the_setting(
    pg_client, db_session, signing, monkeypatch
):
    _, _, headers, site = published_site(pg_client, db_session)
    monkeypatch.setattr(settings, "SITE_PREVIEW_TTL_SECONDS", 999_999)
    claims = verify(token_of(mint(pg_client, headers, site["id"])), signing)
    assert claims["exp"] - claims["iat"] == 1800


def test_an_expired_token_is_rejected_and_a_token_signed_by_another_key_is_not_accepted(
    pg_client, db_session, signing
):
    _, _, headers, site = published_site(pg_client, db_session)
    token = token_of(mint(pg_client, headers, site["id"]))
    with pytest.raises(jwt.InvalidSignatureError):
        verify(token, Ed25519PrivateKey.generate())
    expired = jwt.encode(
        {
            "iss": "luran-api",
            "aud": "luran-renderer-preview",
            "sub": site["id"],
            "ver": site["draft_version_id"],
            "iat": int(time.time()) - 4000,
            "exp": int(time.time()) - 10,
            "jti": "x" * 16,
        },
        signing,
        algorithm="EdDSA",
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        verify(expired, signing)
    # the algorithm cannot be downgraded: an unsigned or HS256 token never verifies against the key
    with pytest.raises(jwt.InvalidAlgorithmError):
        jwt.decode(
            jwt.encode({"sub": "x"}, "secret", algorithm="HS256"),
            signing.public_key(),
            algorithms=["EdDSA"],
        )


def test_another_tenants_site_or_version_answers_404_and_mints_nothing(
    pg_client, db_session, signing
):
    _, _, mine, site = published_site(pg_client, db_session)
    _, _, theirs, their_site = published_site(pg_client, db_session, name="Their Shop")
    r = mint(pg_client, mine, their_site["id"])
    assert r.status_code == 404 and r.json()["code"] == "site_not_found"
    # my site with THEIR version id
    r = mint(pg_client, mine, site["id"], version_id=their_site["published_version_id"])
    assert r.status_code == 404 and r.json()["code"] == "version_not_found"
    # an unknown site
    assert mint(pg_client, mine, str(uuid4())).status_code == 404


def test_a_second_site_of_the_same_tenant_cannot_lend_its_version(pg_client, db_session, signing):
    tenant, _, headers, site = published_site(pg_client, db_session)
    other = create_site(pg_client, headers, name="Second Site")
    other_version = add_draft(db_session, tenant, other["id"])
    r = mint(pg_client, headers, site["id"], version_id=str(other_version))
    assert r.status_code == 404 and r.json()["code"] == "version_not_found"


def test_only_a_tenant_admin_may_mint(pg_client, db_session, signing):
    from tests.entitlements.helpers import make_user

    tenant, _, headers, site = published_site(pg_client, db_session)
    _, viewer_headers = make_user(db_session, tenant, role=UserRole.VIEWER)
    assert mint(pg_client, viewer_headers, site["id"]).status_code == 403
    assert pg_client.post(f"{URL}/{site['id']}/preview-token", json={}).status_code in (401, 403)


@pytest.mark.parametrize(
    "path",
    [
        "//evil.example/x",
        "http://evil.example",
        "about",
        "/a?x=1",
        "/a#f",
        "/a\\b",
        "/../etc",
        "/é",
        "/" + "a" * 300,
        "/a b",
    ],
)
def test_the_path_must_be_a_plain_path_on_the_site(pg_client, db_session, signing, path):
    _, _, headers, site = published_site(pg_client, db_session)
    r = mint(pg_client, headers, site["id"], path=path)
    assert r.status_code == 422, path
    assert "evil.example" not in r.text.split("url")[-1] or r.status_code == 422


def test_unknown_request_fields_are_rejected(pg_client, db_session, signing):
    _, _, headers, site = published_site(pg_client, db_session)
    assert mint(pg_client, headers, site["id"], ttl=99999).status_code == 422


def test_without_a_signing_key_or_a_sites_domain_previews_answer_503(
    pg_client, db_session, signing, monkeypatch
):
    _, _, headers, site = published_site(pg_client, db_session)
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", "")
    r = mint(pg_client, headers, site["id"])
    assert r.status_code == 503 and r.json()["code"] == "preview_not_configured"
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", "not a pem")
    assert mint(pg_client, headers, site["id"]).status_code == 503
    other = Ed25519PrivateKey.generate().public_key()
    pem_public = other.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", pem_public)  # a public key is no key
    assert mint(pg_client, headers, site["id"]).status_code == 503
    monkeypatch.setattr(settings, "SITE_PREVIEW_PRIVATE_KEY", _pem(signing))
    monkeypatch.setattr(settings, "SITES_BASE_DOMAIN", "")
    assert mint(pg_client, headers, site["id"]).status_code == 503


def test_a_suspended_site_gets_no_preview(pg_client, db_session, signing):
    _, _, headers, site = published_site(pg_client, db_session)
    db_session.get(Site, site["id"]).status = SiteStatus.SUSPENDED
    db_session.commit()
    r = mint(pg_client, headers, site["id"])
    assert r.status_code == 403 and r.json()["code"] == "site_suspended"


def test_a_site_with_no_version_has_nothing_to_preview(pg_client, db_session, signing):
    _, _, headers = new_tenant(db_session)
    site = create_site(pg_client, headers)
    r = mint(pg_client, headers, site["id"])
    assert r.status_code == 409 and r.json()["code"] == "no_draft_version"


def test_minting_is_rate_limited_per_user(pg_client, db_session, signing, monkeypatch):
    from app.utils.http_rate_limiter import site_preview_rate_limiter

    _, _, headers, site = published_site(pg_client, db_session)
    monkeypatch.setattr(site_preview_rate_limiter, "max_calls", 2)
    codes = [mint(pg_client, headers, site["id"]).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_the_private_key_never_appears_in_a_response_or_a_log(
    pg_client, db_session, signing, caplog
):
    _, _, headers, site = published_site(pg_client, db_session)
    r = mint(pg_client, headers, site["id"])
    pem = _pem(signing)
    assert "PRIVATE KEY" not in r.text and pem.splitlines()[1] not in r.text
    assert "PRIVATE KEY" not in caplog.text
