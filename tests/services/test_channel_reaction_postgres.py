"""The reaction upsert and its unique target on real Postgres (SQLite cannot prove ON CONFLICT)."""

from alembic import command
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.db.models.explore import ChannelPostReaction
from app.services.channel_reaction_service import ChannelReactionService
from tests.migrations.test_wa10_whatsapp_channel import (  # noqa: F401  (fixtures + helper)
    _cfg,
    keep_logging,
    scratch_db,
)
from tests.services.test_channel_reaction_service import _customer, _post
from datetime import UTC, datetime, timedelta


def test_upsert_on_postgres_replaces_in_place_and_keeps_created_at(scratch_db):  # noqa: F811
    command.upgrade(_cfg(), "head")
    db = sessionmaker(bind=scratch_db)()
    try:
        c = _customer(db)
        post = _post(db)
        cid, pid = c.id, post.id
        svc = ChannelReactionService(db)

        assert svc.set_reaction(cid, pid, "upvote").counts.upvote == 1
        old = datetime.now(UTC) - timedelta(hours=1)
        row = db.scalars(select(ChannelPostReaction)).one()
        row.created_at = old
        row.updated_at = old
        db.commit()

        out = svc.set_reaction(cid, pid, "love")
        assert out.counts.model_dump() == {"upvote": 0, "celebrate": 0, "love": 1}
        assert out.my_reaction == "love"
        assert svc.set_reaction(cid, pid, "love") == out

        db.expire_all()
        assert db.scalar(select(func.count()).select_from(ChannelPostReaction)) == 1
        row = db.scalars(select(ChannelPostReaction)).one()
        assert row.created_at == old
        assert row.updated_at > old + timedelta(minutes=30)
        assert row.tenant_id == post.tenant_id
    finally:
        db.close()
