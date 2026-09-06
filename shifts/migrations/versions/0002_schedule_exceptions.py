"""schedule exceptions (ADR 0024)

Revision ID: 0002
Revises: 0001
Create Date: 2026-09-06 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TENANT_PREDICATE = (
    "current_setting('app.bypass_rls', true) = 'on' "
    "OR organization_id = NULLIF(current_setting('app.organization_id', true), '')::uuid"
)


def upgrade() -> None:
    # Новые значения перечислений: причина освобождения места и сущность аудита.
    op.execute("ALTER TYPE reason_code ADD VALUE IF NOT EXISTS 'schedule_exception'")
    op.execute("ALTER TYPE audit_entity ADD VALUE IF NOT EXISTS 'schedule_exception'")
    op.create_table(
        'schedule_exceptions',
        sa.Column('id', sa.UUID(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('organization_id', sa.UUID(), nullable=False),
        sa.Column('assignment_id', sa.UUID(), nullable=False),
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('window_code', sa.String(length=8), nullable=True),  # NULL — выходной
        sa.Column('comment', sa.String(length=200), nullable=True),
        sa.Column('created_by', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(
            ['assignment_id'], ['schedule_assignments.id'],
            name=op.f('fk_schedule_exceptions_assignment_id_schedule_assignments'),
        ),
        sa.ForeignKeyConstraint(
            ['created_by'], ['employees.id'], name=op.f('fk_schedule_exceptions_created_by_employees')
        ),
        sa.ForeignKeyConstraint(
            ['organization_id'], ['organizations.id'],
            name=op.f('fk_schedule_exceptions_organization_id_organizations'),
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_schedule_exceptions')),
        sa.UniqueConstraint('assignment_id', 'day', name=op.f('uq_schedule_exceptions_assignment_id_day')),
    )
    op.create_index(
        op.f('ix_schedule_exceptions_organization_id'), 'schedule_exceptions', ['organization_id'], unique=False
    )
    # RLS — второй слой изоляции организаций (ADR 0001), как у остальных таблиц.
    op.execute("ALTER TABLE schedule_exceptions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE schedule_exceptions FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY schedule_exceptions_tenant ON schedule_exceptions "
        f"USING ({TENANT_PREDICATE}) WITH CHECK ({TENANT_PREDICATE})"
    )


def downgrade() -> None:
    op.execute("DROP POLICY schedule_exceptions_tenant ON schedule_exceptions")
    op.drop_index(op.f('ix_schedule_exceptions_organization_id'), table_name='schedule_exceptions')
    op.drop_table('schedule_exceptions')
    # Значения перечислений остаются: PostgreSQL не умеет удалять их из типа.
