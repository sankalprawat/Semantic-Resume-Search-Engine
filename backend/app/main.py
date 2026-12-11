import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.api import api_router
from app.core.config import settings, telemetry

logger = logging.getLogger(__name__)

try:
    from apphealthtele_sdk import AppHealthMiddleware
except ImportError:
    AppHealthMiddleware = None  # type: ignore[assignment,misc]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Application lifespan handler.
    Initializes local storage directories and pre-warms connections.
    """
    settings.STORAGE_LOCAL_DIR.mkdir(parents=True, exist_ok=True)
    if not settings.SUPABASE_URL.strip() and not settings.SUPABASE_JWT_SECRET.strip():
        logger.warning(
            "Neither SUPABASE_URL nor SUPABASE_JWT_SECRET is configured; "
            "all authenticated API routes will fail closed with 401."
        )
    try:
        yield
    finally:
        if telemetry is not None:
            telemetry.shutdown()


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="Multi-Candidate Semantic Talent Engine - Retrieval-Augmented Hiring Intelligence",
    version="1.0.0",
    openapi_url=f"{settings.API_V1_PREFIX}/openapi.json" if settings.DEBUG else None,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    lifespan=lifespan,
)

# Configure CORS for Next.js frontend
if settings.CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_origin_regex=settings.CORS_ORIGIN_REGEX,
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

if AppHealthMiddleware is not None and telemetry is not None:
    app.add_middleware(AppHealthMiddleware, client=telemetry)

# Mount versioned API routes
app.include_router(api_router, prefix=settings.API_V1_PREFIX)


@app.get("/health", tags=["Health"])
@app.get(f"{settings.API_V1_PREFIX}/health", tags=["Health"])
async def health_check() -> dict[str, str]:
    """Health check endpoint for container probes and uptime monitors."""
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "embedding_model": settings.EMBEDDING_MODEL,
        "completion_model": settings.COMPLETION_MODEL,
    }


@app.get("/", tags=["Root"])
async def root() -> dict[str, str]:
    payload = {
        "message": "Welcome to the Multi-Candidate Semantic Talent Engine API",
        "api_v1": settings.API_V1_PREFIX,
    }
    if settings.DEBUG:
        payload["documentation"] = "/docs"
    return payload
