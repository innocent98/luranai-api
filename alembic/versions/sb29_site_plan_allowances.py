"""Site Builder plan allowances: the owner's real numbers replace sb27's provisional ones

Revision ID: sb29_site_plan_allowances
Revises: sb27_site_chat
Create Date: 2026-12-23

Docs: docs/sop/site-plan-allowances.md.

Moves four tiers off the provisional builder numbers frozen by sb20 (`max_sites`) and sb27 (credits,
AI pictures). Enterprise (unlimited) is unchanged; Lite changes only its AI pictures.

| tier         | credits / month | AI pictures / month | sites       |
|--------------|-----------------|---------------------|-------------|
| free         | 100 -> 50       | 0                   | 1           |
| trial        | 200 -> 100      | 2                   | 1           |
| lite         | 500             | 10 -> 8             | 1           |
| professional | 2000 -> 1500    | 40 -> 50            | 3           |
| growth       | 6000 -> 3000    | 150 -> 80           | 10 -> 8     |

Only a value still holding the old provisional number is changed, one column at a time: a column an
admin edited by hand is never overwritten, and a second run changes nothing. A tenant's
`tenant_capabilities` snapshot is brought in line with its plan row when it still holds the old number
and the field is not named in `override_flags` (an override always wins).

Lowering Growth's `max_sites` removes nothing: the cap is checked only when a site is CREATED
(`SiteService.create`), so a tenant already above it keeps, views and edits every site and simply
cannot add another until it is below the cap.

Reversible: the downgrade puts the sb27 numbers back under the same rules. Data-only: no DDL, no
locks beyond the row updates (a handful of plan rows, one UPDATE per changed column on
`tenant_capabilities`).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "sb29_site_plan_allowances"
down_revision: str | Sequence[str] | None = "sb27_site_chat"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("subscription_plans", "tenant_capabilities")

# Frozen: tier -> column -> (provisional value from sb20/sb27, the owner's value).
CHANGES: dict[str, dict[str, tuple[int, int]]] = {
    "free": {"max_site_credits_per_month": (100, 50)},
    "trial": {"max_site_credits_per_month": (200, 100)},
    "lite": {"max_site_ai_images_per_month": (10, 8)},
    "professional": {
        "max_site_credits_per_month": (2000, 1500),
        "max_site_ai_images_per_month": (40, 50),
    },
    "growth": {
        "max_site_credits_per_month": (6000, 3000),
        "max_site_ai_images_per_month": (150, 80),
        "max_sites": (10, 8),
    },
}

_COLUMNS = {col for changes in CHANGES.values() for col in changes}


def _move(*, forward: bool) -> None:
    bind = op.get_bind()
    for tier, changes in CHANGES.items():
        for column, (provisional, owners) in changes.items():
            if column not in _COLUMNS:  # the names below are interpolated: constants only
                raise ValueError(column)
            old, new = (provisional, owners) if forward else (owners, provisional)
            # The plan row: only a column still on the old number.
            bind.execute(
                sa.text(
                    f"UPDATE subscription_plans SET {column} = :new "  # noqa: S608
                    f"WHERE tier = :tier AND {column} = :old"
                ),
                {"new": new, "old": old, "tier": tier},
            )
            # The tenants' snapshots: the same rule, never a field an admin override names, and set
            # from the plan row so a snapshot and a hand-edited plan row cannot disagree.
            bind.execute(
                sa.text(
                    f"UPDATE tenant_capabilities AS tc SET {column} = p.{column} "  # noqa: S608
                    "FROM tenants AS t, subscription_plans AS p "
                    "WHERE tc.tenant_id = t.id AND t.subscription_tier = :tier "
                    f"AND p.tier = :tier AND tc.{column} = :old "
                    "AND NOT COALESCE("
                    "jsonb_typeof(CAST(tc.override_flags AS jsonb)) = 'object' "
                    "AND jsonb_exists(CAST(tc.override_flags AS jsonb), :column), false)"
                ),
                {"old": old, "tier": tier, "column": column},
            )


def upgrade() -> None:
    _move(forward=True)


def downgrade() -> None:
    _move(forward=False)
