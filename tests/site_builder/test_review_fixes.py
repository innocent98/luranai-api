"""Regressions from security reviews that still apply: the failed-attempt cap and the brief's image hosts."""

from uuid import UUID

import pytest

from app.core.config import settings
from app.db.models.site import SiteGenerationJob, SiteJobKind, SiteJobStatus
from app.site_builder.brief import check_brief
from app.site_builder.usage import count_failed_jobs
from tests.site_builder.conftest import create_site
from tests.site_builder.sb_fixtures import raw_brief


@pytest.fixture
def site(pg_client, owner):
    _, _, headers = owner
    return create_site(pg_client, headers, name="Glow Beauty Lounge")


# --- a provider timeout costs money: it counts toward the cap ------------------------------------


@pytest.mark.parametrize("code", ["model_error", "timed_out"])
def test_model_errors_and_timeouts_after_an_attempt_count_toward_the_cap(
    db_session, owner, site, code
):
    tenant, _, _ = owner

    def job(key, attempts):
        db_session.add(
            SiteGenerationJob(
                tenant_id=tenant.id,
                site_id=UUID(site["id"]),
                kind=SiteJobKind.GENERATE,
                status=SiteJobStatus.FAILED,
                error_code=code,
                attempts=attempts,
                idempotency_key=key,
            )
        )

    job(f"ran-{code}-padding", 1)
    job(f"never-ran-{code}", 0)
    db_session.commit()
    assert count_failed_jobs(db_session, tenant.id, SiteJobKind.GENERATE) == 1


# --- images may only come from our own asset host ----------------------------------------------


def _with_image(url):
    b = raw_brief("glow-salon")
    b["images"] = [url]
    return b


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/pixel.gif?uid=1",
        "https://res.cloudinary.com/someone-elses-cloud/image/upload/x.jpg",
        "https://res.cloudinary.com.evil.example/luran-cloud/image/upload/x.jpg",
        "https://picsum.photos/seed/x/1200/800",
        "https://res.cloudinary.com/luran-cloud/image/fetch/https://evil.example/p.gif",
        "https://res.cloudinary.com/luran-cloud/image/upload/../../other-cloud/image/upload/x.jpg",
        "https://res.cloudinary.com/luran-cloud/image/upload/%2e%2e/other/x.jpg",
        "https://res.cloudinary.com/luran-cloud/image/upload/a%2fb.jpg",
        "https://res.cloudinary.com/luran-cloud/image/upload/a\\b.jpg",
        "https://res.cloudinary.com/luran-cloud/raw/upload/x.html",
        "https://res.cloudinary.com/luran-cloud/video/upload/x.mp4",
    ],
)
def test_an_image_from_another_host_is_refused_at_validation(monkeypatch, url):
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "luran-cloud")
    monkeypatch.setattr(settings, "SITE_BUILDER_IMAGE_HOSTS", "illustrations.luran.example")
    faults = check_brief(_with_image(url))
    assert [f.code for f in faults] == ["image_host_not_allowed"], url
    assert faults[0].path == "images[0]"


def test_our_own_cloudinary_account_and_the_illustration_host_are_allowed(monkeypatch):
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "luran-cloud")
    monkeypatch.setattr(settings, "SITE_BUILDER_IMAGE_HOSTS", "illustrations.luran.example")
    for url in (
        "https://res.cloudinary.com/luran-cloud/image/upload/luran/offerings/a.jpg",
        "https://illustrations.luran.example/set-1/hero.svg",
    ):
        assert check_brief(_with_image(url)) == [], url


def test_the_logo_and_offering_photos_are_checked_too(monkeypatch):
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "luran-cloud")
    monkeypatch.setattr(settings, "SITE_BUILDER_IMAGE_HOSTS", "")
    b = raw_brief("glow-salon")
    b["images"] = []
    b["brand"]["logoUrl"] = "https://evil.example/logo.png"
    b["offerings"][0]["imageUrl"] = "https://evil.example/o.png"
    paths = sorted(f.path for f in check_brief(b) if f.code == "image_host_not_allowed")
    assert paths == ["brand.logoUrl", "offerings[0].imageUrl"]
