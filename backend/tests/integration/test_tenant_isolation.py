import io
import shutil
from uuid import uuid4

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import settings
from app.main import app
from app.models.evaluation import Evaluation, EvaluationCitation
from app.services.chunking import ChunkResult
from app.services.embeddings import embedding_service
from app.services.vector_store import vector_store


def _dummy_pdf_bytes(text: str = "Alice Owner\nDistributed Systems Engineer") -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text(pymupdf.Point(50, 72), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def _dummy_embedding(seed: float = 0.05) -> list[float]:
    vec = [0.0] * settings.EMBEDDING_DIMENSION
    vec[0] = 1.0
    vec[1] = seed
    return vec


@pytest.mark.asyncio
async def test_cross_tenant_idor_isolation(test_session: AsyncSession):
    user_a = AuthenticatedUser(id=f"tenant-a-{uuid4().hex[:8]}", email="a@example.com")
    user_b = AuthenticatedUser(id=f"tenant-b-{uuid4().hex[:8]}", email="b@example.com")
    active_user = {"current": user_a}

    pool = await vector_store.create_pool(
        session=test_session,
        title=f"Tenant A Private Pool {uuid4().hex[:6]}",
        description="Confidential hiring requisition",
        owner_id=user_a.id,
    )
    pool_storage = settings.STORAGE_LOCAL_DIR / str(pool.id)
    pool_storage.mkdir(parents=True, exist_ok=True)

    app.dependency_overrides[get_current_user] = lambda: active_user["current"]
    try:
        pdf_bytes = _dummy_pdf_bytes()
        pdf_path = pool_storage / "alice_private.pdf"
        pdf_path.write_bytes(pdf_bytes)

        chunk = ChunkResult(
            chunk_index=0,
            page_number=1,
            text_content="Architected Apache Kafka streaming backbone.",
            token_count=8,
            bounding_boxes=[{"x0": 0.1, "y0": 0.1, "x1": 0.8, "y1": 0.15}],
        )
        candidate, resume, chunk_rows = await vector_store.save_candidate_and_resume(
            session=test_session,
            pool_id=pool.id,
            candidate_name="Alice Owner",
            filename="alice_private.pdf",
            file_path=pdf_path.as_posix(),
            file_size_bytes=len(pdf_bytes),
            page_count=1,
            raw_text="Alice Owner\nArchitected Apache Kafka streaming backbone.",
            is_scanned=False,
            chunks=[chunk],
            embeddings=[_dummy_embedding()],
        )

        eval_row = Evaluation(
            id=uuid4(),
            pool_id=pool.id,
            query_text="Kafka streaming",
            synthesis_markdown="Alice built Kafka [Candidate: Alice Owner | Chunk: C1].",
            candidate_ids=[str(candidate.id)],
        )
        test_session.add(eval_row)
        test_session.add(
            EvaluationCitation(
                id=uuid4(),
                evaluation_id=eval_row.id,
                candidate_id=candidate.id,
                chunk_id=chunk_rows[0].id,
                citation_index=1,
                source_text=chunk.text_content,
                page_number=1,
                bounding_boxes=chunk.bounding_boxes,
            )
        )
        await test_session.commit()

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            # User B cannot see or access any of User A's resources (all return 404)
            active_user["current"] = user_b

            list_b = await ac.get("/api/v1/pools/")
            assert list_b.status_code == 200
            assert all(item["id"] != str(pool.id) for item in list_b.json())

            assert (await ac.get(f"/api/v1/pools/{pool.id}")).status_code == 404
            assert (await ac.get(f"/api/v1/pools/{pool.id}/candidates")).status_code == 404
            assert (await ac.delete(f"/api/v1/pools/{pool.id}")).status_code == 404
            assert pool_storage.exists(), "Cross-tenant delete must not touch disk storage"

            upload_files = [("files", ("cv.pdf", io.BytesIO(pdf_bytes), "application/pdf"))]
            assert (
                await ac.post(f"/api/v1/resumes/{pool.id}/upload", files=upload_files)
            ).status_code == 404

            assert (
                await ac.post(
                    f"/api/v1/pools/{pool.id}/search",
                    json={"query": "Kafka", "top_k": 5, "min_similarity": 0.2},
                )
            ).status_code == 404

            assert (
                await ac.post(
                    f"/api/v1/pools/{pool.id}/evaluate/stream",
                    json={"query": "Kafka", "top_k": 5, "min_similarity": 0.2},
                )
            ).status_code == 404

            assert (await ac.get(f"/api/v1/pools/{pool.id}/evaluations")).status_code == 404
            assert (
                await ac.get(f"/api/v1/pools/{pool.id}/evaluations/{eval_row.id}")
            ).status_code == 404
            assert (await ac.get(f"/api/v1/resumes/{candidate.id}/file")).status_code == 404

            # User A retains full access to their own resources
            active_user["current"] = user_a

            list_a = await ac.get("/api/v1/pools/")
            assert list_a.status_code == 200
            assert any(item["id"] == str(pool.id) for item in list_a.json())

            assert (await ac.get(f"/api/v1/pools/{pool.id}")).status_code == 200
            assert (await ac.get(f"/api/v1/pools/{pool.id}/candidates")).status_code == 200
            assert (await ac.get(f"/api/v1/pools/{pool.id}/evaluations")).status_code == 200
            assert (
                await ac.get(f"/api/v1/pools/{pool.id}/evaluations/{eval_row.id}")
            ).status_code == 200

            file_res = await ac.get(f"/api/v1/resumes/{candidate.id}/file")
            assert file_res.status_code == 200
            assert file_res.content.startswith(b"%PDF-")
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        await vector_store.delete_pool(session=test_session, pool_id=pool.id, owner_id=user_a.id)
        shutil.rmtree(pool_storage, ignore_errors=True)


@pytest.mark.asyncio
async def test_seed_sample_pool_is_isolated_per_user(
    test_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
):
    user_a = AuthenticatedUser(id=f"seed-a-{uuid4().hex[:8]}", email="seed-a@example.com")
    user_b = AuthenticatedUser(id=f"seed-b-{uuid4().hex[:8]}", email="seed-b@example.com")
    active_user = {"current": user_a}

    async def _fake_embed_batch(texts: list[str]) -> list[list[float]]:
        return [_dummy_embedding(0.01 * (i + 1)) for i in range(len(texts))]

    monkeypatch.setattr(embedding_service, "embed_texts_batch", _fake_embed_batch)
    app.dependency_overrides[get_current_user] = lambda: active_user["current"]

    pool_a_id = None
    pool_b_id = None
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            res_a = await ac.post("/api/v1/pools/seed-sample")
            assert res_a.status_code == 200
            pool_a_id = res_a.json()["id"]

            # Re-calling as User A returns the same sample pool
            res_a_repeat = await ac.post("/api/v1/pools/seed-sample")
            assert res_a_repeat.status_code == 200
            assert res_a_repeat.json()["id"] == pool_a_id

            # Calling as User B creates an isolated sample pool
            active_user["current"] = user_b
            res_b = await ac.post("/api/v1/pools/seed-sample")
            assert res_b.status_code == 200
            pool_b_id = res_b.json()["id"]
            assert pool_b_id != pool_a_id
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        if pool_a_id:
            await vector_store.delete_pool(
                session=test_session,
                pool_id=uuid4().__class__(pool_a_id),
                owner_id=user_a.id,
            )
            shutil.rmtree(settings.STORAGE_LOCAL_DIR / pool_a_id, ignore_errors=True)
        if pool_b_id:
            await vector_store.delete_pool(
                session=test_session,
                pool_id=uuid4().__class__(pool_b_id),
                owner_id=user_b.id,
            )
            shutil.rmtree(settings.STORAGE_LOCAL_DIR / pool_b_id, ignore_errors=True)
