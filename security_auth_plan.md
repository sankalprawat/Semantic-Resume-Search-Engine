# Security Implementation Plan — Finding #1 (Authentication, Authorization & Tenant Isolation)

> **Branching Note:** Implement this plan on a **separate dedicated branch** (e.g., `feature/auth-and-tenant-isolation`) after merging `security_fixes.md` (Findings #2–#8).

---

## Vulnerability Summary (Finding #1)

Every API route under `/api/v1` (and the duplicate unversioned root router mount in `backend/app/main.py:55-56`) is currently unauthenticated and unscoped:
- `GET /api/v1/pools/`, `GET /api/v1/pools/{pool_id}/candidates` expose all talent pools and candidate PII.
- `GET /api/v1/resumes/{candidate_id}/file` downloads any candidate's raw PDF by UUID without verifying pool ownership (IDOR).
- `DELETE /api/v1/pools/{pool_id}` cascade-deletes any pool and its data.
- `POST /api/v1/resumes/{pool_id}/upload`, `POST /api/v1/pools/{pool_id}/search`, `POST /api/v1/pools/{pool_id}/evaluate/stream`, and `POST /api/v1/pools/seed-sample` allow unauthenticated callers to exhaust paid Gemini API quotas.

---

## Phased Implementation Plan

### Phase 1: Authentication Middleware / Dependency (Backend)
1. **Choose identity provider:**
   - **Recommended for production multi-user:** Verify Supabase Auth JWTs (or OIDC JWTs via `PyJWT` / JWKS) in a FastAPI dependency `get_current_user(creds: HTTPAuthorizationCredentials = Security(HTTPBearer())) -> AuthenticatedUser`.
   - **Interim single-tenant option:** Require a server-configured bearer token (`settings.API_AUTH_TOKEN`) validated via `hmac.compare_digest`.
2. **Attach auth globally to `api_router` (`backend/app/api/v1/api.py`):**
   - Pass `dependencies=[Depends(get_current_user)]` to `APIRouter(...)` so every endpoint under `/pools`, `/resumes`, `/search`, and `/evaluations` enforces authentication by default.
   - Remove the duplicate unversioned router mount (`app.include_router(api_router)` in `backend/app/main.py:56`) or confirm it shares the identical auth dependency.
   - Keep only `/health` and `/` unauthenticated (ensure `/health` does not expose sensitive config).

### Phase 2: Database Tenant Ownership & IDOR Prevention (Backend)
1. **Schema migration (`backend/alembic/versions/`):**
   - Add `owner_id: Mapped[str]` (indexed, `NOT NULL`) to `TalentPool` (`backend/app/models/pool.py`).
2. **Enforce ownership on every query (`backend/app/services/vector_store.py` & `backend/app/services/rag_engine.py`):**
   - `create_pool`: stamp `owner_id=current_user.id`.
   - `list_pools`, `get_pool_with_count`, `pool_exists`, `delete_pool`: filter by `TalentPool.owner_id == current_user.id`.
   - `get_candidate_resume` (`backend/app/api/v1/endpoints/resumes.py:183-195`): join `Resume -> Candidate -> TalentPool` and filter by `TalentPool.owner_id == current_user.id` so knowing a `candidate_id` UUID cannot read another tenant's PDF.
   - `get_evaluation` / `list_evaluations_for_pool` (`backend/app/api/v1/endpoints/evaluations.py`): verify `pool_id` belongs to `current_user.id`.
   - `semantic_search` (`backend/app/services/vector_store.py:350-355`): add `AND pool_id IN (SELECT id FROM talent_pools WHERE id = :pool_id AND owner_id = :owner_id)` to the `pool_cands` CTE.

### Phase 3: Frontend Authenticated Requests & PDF Viewer Auth
1. **`frontend/src/lib/api.ts`:**
   - Attach `Authorization: Bearer <access_token>` to all `fetch` calls (`fetchPools`, `createPool`, `deletePool`, `fetchCandidates`, `uploadResumes`, `streamEvaluation`).
2. **`frontend/src/components/viewer/GroundedPdfViewer.tsx` (lines 111–115):**
   - Pass `httpHeaders: { Authorization: \`Bearer \${token}\` }` inside `pdfjs.getDocument({ url: pdfUrl, isEvalSupported: false, httpHeaders })` so PDF downloads authenticate cleanly without placing tokens in URL query parameters.
3. **CORS (`backend/app/main.py`):**
   - Keep `allow_credentials=False` if using `Authorization: Bearer` headers (preferred—avoids CSRF). If switching to `HttpOnly; Secure; SameSite=Lax` cookies, enable `allow_credentials=True` only for explicit `CORS_ORIGINS` and add CSRF protection on state-changing routes.

### Phase 4: Verification & Regression Tests
1. Add Pytest tests verifying:
   - Missing or invalid `Authorization` header returns `401 Unauthorized` on all `/api/v1/*` routes.
   - User A cannot `GET`, `DELETE`, `POST /upload`, `POST /search`, `POST /evaluate/stream`, or `GET /resumes/{candidate_id}/file` on User B's pool/candidate (`404` / `403`).
2. Run:
   ```powershell
   cd backend
   .\.venv\Scripts\pytest.exe
   cd ..\frontend
   npm run build
   ```
