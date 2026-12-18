"""Site Builder public API: plan-lapse clock and chat key columns on sites

Revision ID: sb21_site_public_api
Revises: sb20_site_builder_entitlements
Create Date: 2026-12-19

Docs: luran-sites docs/public-api.md (the contract) and docs/sop/site_builder_public_api.md.

`sites` gains three NULLABLE columns, nothing else changes and no data is touched:

* `plan_lapsed_at`: when the tenant lost the right to publish while the site was live (the 14 day
  grace clock). NULL = in good standing. Maintained by the lapse sweep; cleared on re-upgrade.
* `plan_offline_notified_at`: when the sweep told the renderer the grace period ended.
* `chat_public_key`: the chat widget's public key (`pk_live_...`) minted at first publish.

Idempotent (each add checks first) and reversible (the downgrade drops the three columns, which
loses the grace clocks and the stored chat keys; the next publish mints a new chat key). Nullable
adds rewrite no rows; `lock_timeout` makes it give up instead of queueing behind a long transaction.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb21_site_public_api"
down_revision: str | Sequence[str] | None = "sb20_site_builder_entitlements"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    ("plan_lapsed_at", sa.DateTime(timezone=True)),
    ("plan_offline_notified_at", sa.DateTime(timezone=True)),
    ("chat_public_key", sa.String(80)),
)


def _columns(bind) -> set[str]:
    return {c["name"] for c in sa.inspect(bind).get_columns("sites")}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("SET LOCAL lock_timeout = '5s'")
    present = _columns(bind)
    for name, type_ in COLUMNS:
        if name not in present:
            op.add_column("sites", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    present = _columns(bind)
    for name, _type in reversed(COLUMNS):
        if name in present:
            op.drop_column("sites", name)
