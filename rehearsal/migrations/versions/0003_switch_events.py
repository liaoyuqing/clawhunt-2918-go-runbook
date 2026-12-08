"""发布新增：切换事件审计表与报名查询索引。

Revision ID: 0003_switch_events
Revises: 0002_feature_flags
Create Date: 2026-12-05 10:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_switch_events"
down_revision: Union[str, None] = "0002_feature_flags"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "switch_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("step_id", sa.String(16), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("conclusion", sa.String(16), nullable=False),
        sa.Column("detail", postgresql.JSONB(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_registrations_event_status", "registrations", ["event_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_registrations_event_status", table_name="registrations")
    op.drop_table("switch_events")
