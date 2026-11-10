"""Knowledge Writer usage: one row per tenant per calendar month (UTC).

`turns_used` is what the monthly cap counts; it is only ever changed by the single atomic
statements in `app/services/kb_writer_usage.py`. The token totals are recorded for cost review and
never limit anything.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin


class KbWriterUsage(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "kb_writer_usage"
    __table_args__ = (
        UniqueConstraint("tenant_id", "period_start", name="uq_kb_writer_usage_tenant_period"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    # First instant of the month, naive UTC: the value `month_start()` returns.
    period_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    turns_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    prompt_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    completion_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
