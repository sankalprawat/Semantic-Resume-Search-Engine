"""add pool owner_id and enable default-deny RLS

Revision ID: 0002_add_pool_owner_id_and_rls
Revises: 0001_initial_schema
Create Date: 2026-12-11 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_add_pool_owner_id_and_rls"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DOMAIN_TABLES: tuple[str, ...] = (
    "talent_pools",
    "candidates",
    "resumes",
    "resume_chunks",
    "evaluations",
    "evaluation_citations",
)


def upgrade() -> None:
    # 1. Add owner_id column as nullable first to allow safe backfill
    op.add_column("talent_pools", sa.Column("owner_id", sa.String(length=255), nullable=True))

    # 2. Backfill existing pools with sentinel owner_id
    op.execute("UPDATE talent_pools SET owner_id = 'legacy-unassigned' WHERE owner_id IS NULL;")

    # 3. Enforce NOT NULL and index owner_id for tenant-scoped queries
    op.alter_column(
        "talent_pools",
        "owner_id",
        existing_type=sa.String(length=255),
        nullable=False,
    )
    op.create_index(op.f("ix_talent_pools_owner_id"), "talent_pools", ["owner_id"], unique=False)

    # 4. Enable default-deny Row-Level Security (without FORCE ROW LEVEL SECURITY)
    # Blocks direct PostgREST anon/authenticated access while FastAPI table owner remains gateway.
    for table in _DOMAIN_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")


def downgrade() -> None:
    for table in reversed(_DOMAIN_TABLES):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")

    op.drop_index(op.f("ix_talent_pools_owner_id"), table_name="talent_pools")
    op.drop_column("talent_pools", "owner_id")
