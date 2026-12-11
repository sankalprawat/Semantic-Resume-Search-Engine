# Security Implementation Plan — Finding #1 (Authentication, Authorization & Tenant Isolation)

> **Branching & Guardrails Note:**
> - `security-testing` (Findings #2–#8) has been merged into `main`. This overhaul is tracked on the dedicated branch `feature/auth-and-tenant-isolation`.
> - **`AGENTS.md` Scope Approval:** Implementing this plan explicitly authorizes creating the new auth, migration, frontend callback/component, and test files listed below, as well as removing the duplicate unversioned root router mount in `backend/app/main.py:56`.

---

## Vulnerability Summary (Finding #1)

Every API route under `/api/v1` (and the duplicate unversioned root router mount in `backend/app/main.py:55-56`) is currently unauthenticated and unscoped:
- `GET /api/v1/pools/`, `GET /api/v1/pools/{pool_id}/candidates` expose all talent pools and candidate PII.
- `GET /api/v1/resumes/{candidate_id}/file` downloads any candidate's raw PDF by UUID without verifying pool ownership (IDOR).
- `DELETE /api/v1/pools/{pool_id}` cascade-deletes any pool and its data.
- `POST /api/v1/resumes/{pool_id}/upload`, `POST /api/v1/pools/{pool_id}/search`, `POST /api/v1/pools/{pool_id}/evaluate/stream`, and `POST /api/v1/pools/seed-sample` allow unauthenticated callers to exhaust paid Gemini API quotas.

---

## Phased Implementation Plan

### Phase 1: Backend Authentication Dependency & Middleware (Supabase Auth JWTs)
1. **Identity Provider:**
   - **Supabase Auth** (natively supports Google OAuth and Email/Password on the frontend; FastAPI remains provider-agnostic and verifies standard Supabase Auth JWTs).
2. **Dependencies & Configuration:**
   - Add `PyJWT[crypto]` to `backend/requirements.txt`.
   - Add the following settings to `backend/app/core/config.py` and document them in `backend/.env.example`:
     - `SUPABASE_URL: str = ""`
     - `SUPABASE_JWT_SECRET: str = ""`
     - `AUTH_ALLOWED_EMAILS: list[str] | str = []` (comma-separated validator, case-insensitive).
3. **Auth Module (`backend/app/core/auth.py`):**
   - Define `AuthenticatedUser(id: str, email: str | None = None, role: str | None = None)` and FastAPI dependency `get_current_user(...) -> AuthenticatedUser`.
   - **Verification Strategy:**
     - **JWKS-first (`ES256` / `RS256`)** via `{SUPABASE_URL}/auth/v1/.well-known/jwks.json` (cached, fetched off the asyncio event loop via `asyncio.to_thread` or async `httpx`, rotation-safe on unknown `kid`).
     - **Optional `HS256` fallback** when `SUPABASE_JWT_SECRET` is configured.
     - Strictly gate by token header `alg` and an explicit algorithm allowlist (prevent `alg: none` and asymmetric/HMAC algorithm confusion).
   - **Claims Validation:** Verify `exp`, `aud == "authenticated"`, `iss == "{SUPABASE_URL}/auth/v1"` (when `SUPABASE_URL` is configured), and non-empty `sub`.
   - **Fail-Closed Policy:** Always fail-closed (no dev auth bypass flag). If neither `SUPABASE_URL` nor `SUPABASE_JWT_SECRET` is configured, log a startup warning and reject all protected requests.
   - **HTTP Error Contract:** Use `HTTPBearer(auto_error=False)` so missing, malformed, or expired tokens return **`401 Unauthorized`** with `WWW-Authenticate: Bearer` (avoiding FastAPI's default `403` quirk).
   - **Optional Quota Guard (`AUTH_ALLOWED_EMAILS`):** Empty by default (any authenticated Supabase user allowed). When populated, return **`403 Forbidden`** for authenticated users whose email is not in the allowlist.
4. **Router & Public Surface (`backend/app/api/v1/api.py`, `backend/app/main.py`):**
   - Attach `dependencies=[Depends(get_current_user)]` globally on `api_router` so every endpoint under `/pools`, `/resumes`, `/search`, and `/evaluations` enforces authentication by default.
   - Remove the duplicate unversioned root router mount (`app.include_router(api_router)` at `backend/app/main.py:56`). Keep both `/api/v1/pools` and `/api/v1/resumes` mounts inside `api_router`.
   - Keep `/health`, `/api/v1/health`, and `/` public:
     - Drop `environment` from `/health` (retain `status`, `service`, `embedding_model`, `completion_model` for frontend/test compatibility).
     - Omit `documentation: "/docs"` from `/` when `DEBUG=False`.

### Phase 2: Database Tenant Ownership, RLS & IDOR Prevention
1. **Schema & Alembic Migration (`backend/app/models/pool.py`, `backend/alembic/versions/0002_add_pool_owner_id_and_rls.py`):**
   - Add `owner_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)` to `TalentPool`.
   - Migration steps:
     1. Add `owner_id` column as nullable `String(255)`.
     2. Backfill any existing rows with sentinel `'legacy-unassigned'`.
     3. Alter column to `NOT NULL` and create index `ix_talent_pools_owner_id`.
     4. Enable **default-deny PostgreSQL Row-Level Security (RLS)** (`ALTER TABLE <table> ENABLE ROW LEVEL SECURITY;` with zero permissive policies) on all 6 domain tables (`talent_pools`, `candidates`, `resumes`, `resume_chunks`, `evaluations`, `evaluation_citations`). This blocks direct Supabase PostgREST queries using `NEXT_PUBLIC_SUPABASE_ANON_KEY` while FastAPI (connecting via `DATABASE_URL` as table owner) remains the sole data gateway.
2. **Tenant-Scoped Queries & IDOR Prevention:**
   - Return **`404 Not Found`** (never `403`) on cross-tenant UUID lookups to prevent UUID enumeration.
   - `backend/app/services/vector_store.py`:
     - `create_pool`: stamp `owner_id=owner_id`.
     - `list_pools`, `pool_exists`, `get_pool`, `get_pool_with_count`: filter by `TalentPool.owner_id == owner_id`.
     - `delete_pool`: verify `TalentPool.owner_id == owner_id` before deleting the DB row and on-disk storage directory.
     - `get_candidate_resume`: join `Resume -> Candidate -> TalentPool` filtered by `TalentPool.owner_id == owner_id`.
     - `semantic_search`: add `AND pool_id IN (SELECT id FROM talent_pools WHERE id = :pool_id AND owner_id = :owner_id)` to the `pool_cands` CTE.
   - `backend/app/services/sample_seeder.py`:
     - Scope `seed_or_get_sample_pool` lookup, creation, and `pg_advisory_xact_lock(hashtext(:lock_key))` key (`f"semanticpin_sample_pool_seed:{owner_id}"`) per `current_user.id` so every user gets their own isolated, deletable sample pool.
   - `backend/app/api/v1/endpoints/resumes.py`:
     - Pass `current_user.id` to `pool_exists` in `upload_resumes` and to `get_candidate_resume` in `get_candidate_resume_file`.
     - Remove the legacy hardcoded fallback directory `storage_root / "0310dece-8d3a-4504-802e-f39f03895052" / filename` (`resumes.py:239`).
   - `backend/app/api/v1/endpoints/evaluations.py` & `backend/app/services/rag_engine.py`:
     - Pass `current_user.id` into `pool_exists`, `stream_comparative_synthesis` → `semantic_search`, `list_evaluations_for_pool`, and `get_evaluation` (joining `TalentPool` to verify `owner_id`).
   - `backend/app/api/v1/endpoints/pools.py` & `backend/app/api/v1/endpoints/search.py`:
     - Inject `current_user: AuthenticatedUser = Depends(get_current_user)` and pass `owner_id=current_user.id` to all service calls.

### Phase 3: Frontend Supabase Auth (Google OAuth + Email/Password), Authenticated API & PDF Viewer
1. **Dependencies & Environment (`frontend/package.json`, `frontend/.env.example`):**
   - Add `@supabase/supabase-js`.
   - Document `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_SUPABASE_URL`, and `NEXT_PUBLIC_SUPABASE_ANON_KEY`.
2. **Supabase Client & Auth Gate:**
   - `frontend/src/lib/supabase.ts`: initialize browser Supabase client using PKCE auth flow.
   - `frontend/src/context/AuthContext.tsx`: expose `session`, `user`, `isAuthLoading`, `accessToken`, and `signOut`; subscribe to `onAuthStateChange`.
   - `frontend/src/app/auth/callback/page.tsx`: PKCE OAuth callback handler for Google OAuth code exchange and redirect to `/`.
   - `frontend/src/components/auth/AuthScreen.tsx`: SemanticPin-branded sign-in / sign-up view supporting **"Continue with Google"** (`signInWithOAuth({ provider: "google" })`) and **Email & Password** (Sign In / Sign Up, gracefully handling email-confirmation pending states).
   - `frontend/src/app/page.tsx`: wrap in `AuthProvider`, display `LoadingSplash` while checking session, render `AuthScreen` when unauthenticated, and mount `EngineProvider` (`PoolDataProvider`) **only when authenticated** (guaranteeing zero unauthenticated API calls and full client-state wipe on sign-out). Surface a clear message + Sign Out option if the backend returns `403` (`AUTH_ALLOWED_EMAILS`).
   - `frontend/src/components/layout/Header.tsx`: add a compact signed-in user indicator (email/initials + Lucide icon — no external Google avatar URL needed, preserving strict `img-src` CSP) and Sign Out button.
3. **Authenticated API & PDF Viewer:**
   - `frontend/src/lib/api.ts`: add a helper to fetch a fresh access token via `supabase.auth.getSession()` and attach `Authorization: Bearer <token>` to all authenticated calls (`fetchPools`, `createPool`, `seedSamplePool`, `deletePool`, `fetchCandidates`, `uploadResumes`, `streamEvaluation`), plus clean `401` handling.
   - `frontend/src/components/viewer/GroundedPdfViewer.tsx`: pass `httpHeaders: { Authorization: \`Bearer \${token}\` }` inside `pdfjs.getDocument({ url: pdfUrl, isEvalSupported: false, httpHeaders })` so PDF downloads authenticate cleanly without placing tokens in URL query parameters.
4. **CORS (`backend/app/main.py`):**
   - Keep `allow_credentials=False` with `allow_headers=["Authorization", "Content-Type"]` and `allow_methods=["GET", "POST", "DELETE", "OPTIONS"]`.
5. **External Setup Checklist (Supabase + Google Cloud Console):**
   - Create OAuth Client ID/Secret in Google Cloud Console and configure the Google provider in Supabase Auth.
   - Add Redirect URLs (`http://localhost:3000/auth/callback` and production callback URL) in Supabase Auth URL Configuration.
   - Populate `SUPABASE_URL` (backend) and `NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_ANON_KEY` (frontend).

### Phase 4: Verification & Regression Tests
1. **Update Existing Tests:**
   - Update `test_api_endpoints.py`, `test_vector_search.py`, `test_rag_synthesis.py`, and `test_security_hardening.py` for auth fixtures and `owner_id`.
2. **Add Security & Tenant-Isolation Tests:**
   - Missing, malformed, expired, wrong-`aud`, wrong-`iss`, `alg: none`, and algorithm-confusion JWTs → `401 Unauthorized` + `WWW-Authenticate: Bearer`.
   - JWKS (`ES256`/`RS256`) and `HS256` verification paths + fail-closed behavior when unconfigured.
   - `AUTH_ALLOWED_EMAILS` allowlist → `403 Forbidden` for unlisted user, `200` for listed user.
   - Duplicate unversioned root routes return `404`.
   - Cross-tenant IDOR isolation: User A cannot `GET`, `DELETE`, `POST /upload`, `POST /search`, `POST /evaluate/stream`, `GET /evaluations`, `GET /evaluations/{id}`, or `GET /resumes/{candidate_id}/file` on User B's resources (`404`), and `POST /pools/seed-sample` isolates sample pools per user.
3. **Run Full Verification Suite:**
   ```powershell
   cd backend
   .\.venv\Scripts\pytest.exe
   cd ..\frontend
   npm run build
   ```
