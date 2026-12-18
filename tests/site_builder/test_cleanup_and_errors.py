"""Cloudinary clean-up after a delete, and the narrow unique-violation match."""

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.models.site import AssetSource, SiteAsset, SitePendingAssetDeletion
from app.site_builder import cleanup, slugs
from tests.site_builder.conftest import URL, create_site


def _upload(db, tenant, site_id, public_id):
    db.add(
        SiteAsset(
            site_id=site_id,
            tenant_id=tenant.id,
            source=AssetSource.UPLOAD,
            url=f"https://res.cloudinary.com/demo/image/upload/{public_id}.jpg",
            cloudinary_public_id=public_id,
        )
    )
    db.commit()


@pytest.fixture
def destroyed(monkeypatch):
    calls: list[str] = []
    fail: set[str] = set()

    def fake(public_ids):
        failures = 0
        for pid in public_ids:
            if pid in fail:
                failures += 1
            else:
                calls.append(pid)
        return failures

    monkeypatch.setattr(cleanup, "destroy_assets", fake)
    return calls, fail


def test_images_are_destroyed_only_after_the_delete_commits(
    pg_client, db_session, owner, destroyed
):
    calls, _ = destroyed
    tenant, _, headers = owner
    site = create_site(pg_client, headers)
    from uuid import UUID

    _upload(db_session, tenant, UUID(site["id"]), "luran/sites/t/one")
    _upload(db_session, tenant, UUID(site["id"]), "luran/sites/t/two")
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204
    assert sorted(calls) == ["luran/sites/t/one", "luran/sites/t/two"]
    db_session.expire_all()
    assert db_session.query(SitePendingAssetDeletion).count() == 0  # confirmed, so dequeued


def test_a_failed_destroy_stays_queued_and_is_retried_by_the_next_flush(
    pg_client, db_session, owner, destroyed
):
    calls, fail = destroyed
    tenant, _, headers = owner
    from uuid import UUID

    fail.add("luran/sites/t/stuck")
    site = create_site(pg_client, headers)
    _upload(db_session, tenant, UUID(site["id"]), "luran/sites/t/stuck")
    assert pg_client.delete(f"{URL}/{site['id']}", headers=headers).status_code == 204  # still 204
    db_session.expire_all()
    (row,) = db_session.query(SitePendingAssetDeletion).all()
    assert row.public_id == "luran/sites/t/stuck" and row.attempts == 1 and calls == []

    fail.clear()  # Cloudinary is back; any later flush picks it up
    assert cleanup.flush_pending(db_session) == (1, 0)
    assert calls == ["luran/sites/t/stuck"]
    assert db_session.query(SitePendingAssetDeletion).count() == 0


def test_a_rolled_back_delete_destroys_nothing(db_session, owner, destroyed):
    calls, _ = destroyed
    tenant, _, _ = owner
    cleanup.queue_asset_deletions(db_session, ["luran/sites/t/x"])
    db_session.rollback()
    assert db_session.query(SitePendingAssetDeletion).count() == 0 and calls == []


def test_queueing_the_same_image_twice_is_harmless(db_session):
    cleanup.queue_asset_deletions(db_session, ["a", "a", "b"])
    cleanup.queue_asset_deletions(db_session, ["a"])
    assert db_session.query(SitePendingAssetDeletion).count() == 2


class _Diag:
    def __init__(self, name):
        self.constraint_name = name


class _Orig(Exception):
    def __init__(self, name, text=""):
        super().__init__(text)
        self.diag = _Diag(name)


def test_only_the_slug_index_counts_as_a_slug_race():
    slug = IntegrityError("x", {}, _Orig("ix_sites_slug", "duplicate key unique"))
    other = IntegrityError("x", {}, _Orig("uq_sites_something_else", "duplicate key unique"))
    assert slugs.is_unique_violation(slug) is True
    assert slugs.is_unique_violation(other) is False  # contains "unique", but is not ours
    sqlite = IntegrityError("x", {}, Exception("UNIQUE constraint failed: sites.slug"))
    assert slugs.is_unique_violation(sqlite) is True
    assert slugs.is_unique_violation(IntegrityError("x", {}, Exception("NOT NULL failed"))) is False
