import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


@pytest.mark.asyncio
async def test_database_tables_exist(test_engine: AsyncEngine):
    """Verify that all core tables exist in the public schema."""
    async with test_engine.connect() as conn:
        res = await conn.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public';")
        )
        tables = {r[0] for r in res.fetchall()}

        expected_tables = {
            "alembic_version",
            "talent_pools",
            "candidates",
            "resumes",
            "resume_chunks",
            "evaluations",
            "evaluation_citations",
        }
        assert expected_tables.issubset(tables), f"Missing tables: {expected_tables - tables}"


@pytest.mark.asyncio
async def test_hnsw_index_exists(test_engine: AsyncEngine):
    """Verify that the HNSW cosine index is active on resume_chunks.embedding."""
    async with test_engine.connect() as conn:
        res = await conn.execute(
            text(
                "SELECT indexname, indexdef FROM pg_indexes "
                "WHERE schemaname = 'public' AND tablename = 'resume_chunks';"
            )
        )
        indexes = {r[0]: r[1] for r in res.fetchall()}
        assert "idx_resume_chunks_embedding_hnsw" in indexes
        defn = indexes["idx_resume_chunks_embedding_hnsw"]
        assert "hnsw" in defn.lower()
        assert "vector_cosine_ops" in defn.lower()


@pytest.mark.asyncio
async def test_owner_id_column_index_and_rls_enabled(test_engine: AsyncEngine):
    """Verify talent_pools.owner_id is NOT NULL, indexed, and RLS is enabled on domain tables."""
    async with test_engine.connect() as conn:
        col_res = await conn.execute(
            text(
                "SELECT is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'talent_pools' "
                "AND column_name = 'owner_id';"
            )
        )
        col_row = col_res.first()
        assert col_row is not None, "talent_pools.owner_id column is missing"
        assert col_row[0] == "NO"

        idx_res = await conn.execute(
            text(
                "SELECT indexname FROM pg_indexes "
                "WHERE schemaname = 'public' AND tablename = 'talent_pools';"
            )
        )
        indexes = {r[0] for r in idx_res.fetchall()}
        assert "ix_talent_pools_owner_id" in indexes

        rls_res = await conn.execute(
            text(
                "SELECT relname, relrowsecurity, relforcerowsecurity "
                "FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND relname IN ("
                "'talent_pools', 'candidates', 'resumes', "
                "'resume_chunks', 'evaluations', 'evaluation_citations');"
            )
        )
        rls_rows = {r[0]: (r[1], r[2]) for r in rls_res.fetchall()}
        expected_tables = {
            "talent_pools",
            "candidates",
            "resumes",
            "resume_chunks",
            "evaluations",
            "evaluation_citations",
        }
        assert set(rls_rows.keys()) == expected_tables
        for table_name, (rls_enabled, force_rls) in rls_rows.items():
            assert rls_enabled is True, f"RLS is not enabled on {table_name}"
            assert force_rls is False, (
                f"FORCE ROW LEVEL SECURITY should not be enabled on {table_name}"
            )
