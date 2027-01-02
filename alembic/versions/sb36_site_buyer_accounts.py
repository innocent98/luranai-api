"""Site buyers: accounts, emailed sign-in links, sessions

Revision ID: sb36_site_buyer_accounts
Revises: sb35_site_order_stages
Create Date: 2027-01-02

Docs: docs/sop/site_buyer_sign_in.md.

* `site_accounts`, `site_login_links`, `site_sessions`. `site_id` has no foreign key on purpose (an
  insert would lock the site row from inside a transaction that locks other rows).
* `site_orders.buyer_email_hash` (a keyed hash; the main worker fills it for older orders).
* `sites.buyers_must_sign_in`, off.

Idempotent (skips what exists) and reversible. The downgrade is LOSSY: every buyer account, link,
session, order hash and per-site switch is dropped. Locking: the new order column is nullable and the
new site column has a constant default, so neither table is rewritten; the index on `site_orders` is
built inside the transaction, and everything runs under a 5 s `lock_timeout`.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb36_site_buyer_accounts"
down_revision: str | Sequence[str] | None = "sb35_site_order_stages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = "'queued', 'sending', 'sent', 'failed', 'skipped'"
ORDER_INDEX = "ix_site_orders_buyer_email"
UNHASHED_INDEX = "ix_site_orders_unhashed"  # what the hash job still has to do


def _tenant() -> sa.Column:
    return sa.Column(
        "tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )


def _created() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
    )


def _when(name: str, *, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    tables = set(sa.inspect(op.get_bind()).get_table_names())

    if "buyer_email_hash" not in _columns("site_orders"):
        op.add_column("site_orders", sa.Column("buyer_email_hash", sa.String(64), nullable=True))
    if "buyers_must_sign_in" not in _columns("sites"):
        op.add_column(
            "sites",
            sa.Column(
                "buyers_must_sign_in", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
        )
    order_indexes = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("site_orders")}
    if ORDER_INDEX not in order_indexes:
        op.create_index(ORDER_INDEX, "site_orders", ["site_id", "buyer_email_hash", "created_at"])
    if UNHASHED_INDEX not in order_indexes:
        op.create_index(
            UNHASHED_INDEX,
            "site_orders",
            ["id"],
            postgresql_where=sa.text("buyer_email_hash IS NULL"),
        )

    if "site_accounts" not in tables:
        op.create_table(
            "site_accounts",
            sa.Column("id", sa.Uuid(), primary_key=True),
            _tenant(),
            sa.Column("site_id", sa.Uuid(), nullable=False),
            # Fernet ciphertext (app.core.encryption) in every Text column here
            sa.Column("email", sa.Text(), nullable=False),
            sa.Column("email_hash", sa.CHAR(64), nullable=False),
            sa.Column("name", sa.Text(), nullable=True),
            sa.Column("phone", sa.Text(), nullable=True),
            sa.Column("addresses", sa.Text(), nullable=True),
            _created(),
            _when("last_sign_in_at"),
            sa.UniqueConstraint("site_id", "email_hash", name="uq_site_accounts_site_email"),
        )
        op.create_index(
            "ix_site_accounts_tenant_created", "site_accounts", ["tenant_id", "created_at"]
        )

    if "site_login_links" not in tables:
        op.create_table(
            "site_login_links",
            sa.Column("id", sa.Uuid(), primary_key=True),
            _tenant(),
            sa.Column("site_id", sa.Uuid(), nullable=False),
            sa.Column("email", sa.Text(), nullable=True),
            sa.Column("email_hash", sa.CHAR(64), nullable=False),
            sa.Column("mailbox_hash", sa.CHAR(64), nullable=False),
            sa.Column("ip_hash", sa.CHAR(64), nullable=False),
            sa.Column("known", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("refused", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("token_sha256", sa.CHAR(64), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            _when("claimed_at"),
            _created(),
            _when("expires_at"),
            _when("used_at"),
            sa.UniqueConstraint("token_sha256", name="uq_site_login_links_token"),
            sa.CheckConstraint(f"status IN ({STATUSES})", name="ck_site_login_links_status"),
        )
        for name, column in (
            ("ix_site_login_links_mailbox", "mailbox_hash"),
            ("ix_site_login_links_site", "site_id"),
            ("ix_site_login_links_ip", "ip_hash"),
            ("ix_site_login_links_status", "status"),
        ):
            op.create_index(name, "site_login_links", [column, "created_at"])
        # the platform's daily count filters on the time alone
        op.create_index("ix_site_login_links_created", "site_login_links", ["created_at"])

    if "site_sessions" not in tables:
        op.create_table(
            "site_sessions",
            sa.Column("token_sha256", sa.CHAR(64), primary_key=True),
            _tenant(),
            sa.Column("site_id", sa.Uuid(), nullable=False),
            sa.Column(
                "account_id",
                sa.Uuid(),
                sa.ForeignKey("site_accounts.id", ondelete="CASCADE"),
                nullable=False,
            ),
            _created(),
            _when("expires_at", nullable=False),
        )
        op.create_index("ix_site_sessions_account", "site_sessions", ["account_id"])
        op.create_index("ix_site_sessions_site", "site_sessions", ["site_id"])


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    for name in ("site_sessions", "site_login_links", "site_accounts"):
        if name in tables:
            op.drop_table(name)
    if "site_orders" in tables:
        indexes = {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("site_orders")}
        for name in (ORDER_INDEX, UNHASHED_INDEX):
            if name in indexes:
                op.drop_index(name, table_name="site_orders")
        if "buyer_email_hash" in _columns("site_orders"):
            op.drop_column("site_orders", "buyer_email_hash")
    if "sites" in tables and "buyers_must_sign_in" in _columns("sites"):
        op.drop_column("sites", "buyers_must_sign_in")
